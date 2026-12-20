"""Transport-agnostic telemetry publish / unpack.

LOCAL  : publish_pings() hands an SQS-shaped batch to the fog aggregator in-process, then
         forwards FogCorridors stream records (filtered like FilterCriteria) to the alert engine.
SQS    : FIFO queue, single message group -> the aggregator never runs concurrently, so
         read-modify-write on CellState cannot lose samples. Each message packs up to
         PINGS_PER_MESSAGE pings; send_message_batch sends 10 messages per call and retries
         only the entries reported in Failed.
KINESIS: put_records in chunks of 500, PartitionKey NH44#<vehicle_id>, retrying only the
         failed records (up to 3 backoff attempts).
"""
from __future__ import annotations

import base64
import binascii
import json
import time
import uuid

from common.config import get_settings
from common.http_envelope import from_dynamodb_stream_image

SQS_BATCH = 10
PINGS_PER_MESSAGE = 50
MAX_SQS_BODY_BYTES = 240_000
KINESIS_CHUNK = 500
MAX_ATTEMPTS = 3
MESSAGE_GROUP = "NH44"


class PublishError(RuntimeError):
    pass


def deserialize_image(img: dict) -> dict:
    """Decode either a DynamoDB Streams AttributeValue image or a LocalTable dict."""
    return from_dynamodb_stream_image(img)


def corridor_stream_filter(record: dict) -> bool:
    """Mirror of the FilterCriteria on the FogCorridors stream (typed DDB or plain local)."""
    img = from_dynamodb_stream_image((record.get("dynamodb") or {}).get("NewImage"))
    return record.get("eventName") in ("INSERT", "MODIFY") and img.get("status") == "CONFIRMED_FOG"


def _sqs_event(pings: list[dict]) -> dict:
    return {"Records": [{"messageId": str(uuid.uuid4()), "eventSource": "aws:sqs",
                         "body": json.dumps(p)} for p in pings]}


def deliver_corridor_stream() -> dict:
    """LOCAL only: forward pending corridor stream records to the alert engine."""
    s = get_settings()
    if s.store_backend != "LOCAL" or s.ingestion_transport != "LOCAL":
        return {"batchItemFailures": []}
    from common.store import get_table
    from handlers import alert_engine
    recs = [r for r in get_table("corridors").drain_stream() if corridor_stream_filter(r)]
    if not recs:
        return {"batchItemFailures": []}
    return alert_engine.lambda_handler({"Records": recs}, None)


def _publish_local(pings: list[dict]) -> dict:
    from handlers import fog_aggregator
    failed = 0
    for i in range(0, len(pings), 500):
        res = fog_aggregator.lambda_handler(_sqs_event(pings[i:i + 500]), None)
        failed += len(res.get("batchItemFailures", []))
    deliver_corridor_stream()
    return {"published": len(pings) - failed, "failed": failed}


def _pack_sqs_bodies(pings: list[dict]) -> list[str]:
    bodies: list[str] = []
    chunk: list[dict] = []
    size = 2  # "[]"
    for p in pings:
        encoded = len(json.dumps(p).encode("utf-8"))
        if encoded + 2 > MAX_SQS_BODY_BYTES:
            raise ValueError(f"single ping exceeds SQS body limit ({encoded} bytes)")
        sep = 2 if chunk else 0
        if chunk and (len(chunk) >= PINGS_PER_MESSAGE or size + encoded + sep > MAX_SQS_BODY_BYTES):
            bodies.append(json.dumps(chunk))
            chunk, size, sep = [], 2, 0
        chunk.append(p)
        size += encoded + sep
    if chunk:
        bodies.append(json.dumps(chunk))
    return bodies


def _publish_sqs(pings: list[dict]) -> dict:
    from common.aws_clients import get_sqs_client
    url = get_settings().telemetry_queue_url
    if not url:
        raise ValueError("TELEMETRY_QUEUE_URL must be configured when INGESTION_TRANSPORT=SQS")
    sqs = get_sqs_client()
    is_fifo = url.endswith(".fifo")
    bodies = _pack_sqs_bodies(pings)
    calls = 0
    for i in range(0, len(bodies), SQS_BATCH):
        entries = []
        for j, body in enumerate(bodies[i:i + SQS_BATCH]):
            entry = {"Id": str(j), "MessageBody": body}
            if is_fifo:
                entry["MessageGroupId"] = MESSAGE_GROUP
                entry["MessageDeduplicationId"] = uuid.uuid4().hex
            entries.append(entry)
        for attempt in range(MAX_ATTEMPTS):
            res = sqs.send_message_batch(QueueUrl=url, Entries=entries)
            calls += 1
            failed_ids = {f["Id"] for f in res.get("Failed", [])}
            entries = [e for e in entries if e["Id"] in failed_ids]
            if not entries:
                break
            time.sleep(0.1 * 2 ** attempt)
        if entries:
            raise PublishError(f"SQS rejected {len(entries)} messages after {MAX_ATTEMPTS} attempts")
    return {"published": len(pings), "failed": 0, "messages": len(bodies), "api_calls": calls}


def _publish_kinesis(pings: list[dict]) -> dict:
    from common.aws_clients import get_kinesis_client
    name = get_settings().telemetry_stream_name
    kin = get_kinesis_client()
    calls = 0
    for i in range(0, len(pings), KINESIS_CHUNK):
        recs = [{"Data": json.dumps(p).encode(), "PartitionKey": f"NH44#{p['vehicle_id']}"}
                for p in pings[i:i + KINESIS_CHUNK]]
        for attempt in range(MAX_ATTEMPTS):
            res = kin.put_records(StreamName=name, Records=recs)
            calls += 1
            if not res.get("FailedRecordCount"):
                recs = []
                break
            recs = [r for r, out in zip(recs, res["Records"], strict=True) if out.get("ErrorCode")]
            time.sleep(0.1 * 2 ** attempt)
        if recs:
            raise PublishError(f"Kinesis rejected {len(recs)} records after {MAX_ATTEMPTS} attempts")
    return {"published": len(pings), "failed": 0, "api_calls": calls}


def publish_pings(pings: list[dict]) -> dict:
    transport = get_settings().ingestion_transport
    if transport == "LOCAL":
        return _publish_local(pings)
    if transport == "SQS":
        return _publish_sqs(pings)
    if transport == "KINESIS":
        return _publish_kinesis(pings)
    raise ValueError(f"unknown INGESTION_TRANSPORT {transport}")


def extract_pings(event: dict) -> tuple[list[tuple[str, dict]], list[str]]:
    """Returns ([(item_id, ping)], [failed_item_ids]). An SQS body may hold one ping or a list."""
    good, bad = [], []
    for rec in event.get("Records", []):
        try:
            if rec.get("eventSource") == "aws:kinesis":
                rid = rec["kinesis"]["sequenceNumber"]
                raw = base64.b64decode(rec["kinesis"]["data"], validate=True).decode("utf-8", "replace")
            else:
                rid = rec.get("messageId", "")
                raw = rec.get("body", "")
            payload = json.loads(raw)
        except (KeyError, ValueError, TypeError, binascii.Error):
            if rec.get("eventSource") == "aws:kinesis":
                rid = (rec.get("kinesis") or {}).get("sequenceNumber", "")
            else:
                rid = rec.get("messageId", "")
            bad.append(rid)
            continue
        items = payload if isinstance(payload, list) else [payload]
        if not items or not all(isinstance(p, dict) for p in items):
            bad.append(rid)
            continue
        good += [(rid, p) for p in items]
    return good, bad


def build_batch_failure_response(failed_ids: list[str]) -> dict:
    return {"batchItemFailures": [{"itemIdentifier": fid} for fid in dict.fromkeys(failed_ids)]}
