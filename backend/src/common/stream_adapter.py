"""Transport-agnostic telemetry publish / unpack.

LOCAL : publish_pings() hands an SQS-shaped batch to the fog aggregator in-process, then
        forwards FogCorridors stream records (filtered like the SAM FilterCriteria) to the
        alert engine.
SQS   : FIFO queue, single message group -> the aggregator never runs concurrently, so
        read-modify-write on CellState cannot lose samples. Each message packs up to
        PINGS_PER_MESSAGE pings; send_message_batch sends 10 messages per call and retries
        only the entries reported in Failed.
KINESIS: put_records in chunks of 500, PartitionKey NH44#<vehicle_id>, retrying only the
        failed records (up to 3 backoff attempts). The stream has one shard so the
        aggregator is likewise serialized.
"""
from __future__ import annotations

import base64
import json
import time
import uuid

from common.config import get_settings

SQS_BATCH = 10
PINGS_PER_MESSAGE = 50
KINESIS_CHUNK = 500
MAX_ATTEMPTS = 3
MESSAGE_GROUP = "NH44"


class PublishError(RuntimeError):
    pass


def _image_status(img: dict):
    st = (img or {}).get("status")
    return st.get("S") if isinstance(st, dict) else st


def corridor_stream_filter(record: dict) -> bool:
    """Mirror of the SAM FilterCriteria (works on typed DDB images and plain local ones)."""
    img = (record.get("dynamodb") or {}).get("NewImage") or {}
    return record.get("eventName") in ("INSERT", "MODIFY") and _image_status(img) == "CONFIRMED_FOG"


def deserialize_image(img: dict) -> dict:
    """DDB Streams images are typed ({"S": ..}); local ones are already plain."""
    if img and all(isinstance(v, dict) and len(v) == 1 and next(iter(v)) in
                   ("S", "N", "B", "BOOL", "NULL", "M", "L", "SS", "NS", "BS") for v in img.values()):
        from boto3.dynamodb.types import TypeDeserializer
        td = TypeDeserializer()
        return {k: td.deserialize(v) for k, v in img.items()}
    return img


def _sqs_event(pings: list[dict]) -> dict:
    return {"Records": [{"messageId": str(uuid.uuid4()), "eventSource": "aws:sqs",
                         "body": json.dumps(p)} for p in pings]}


def deliver_corridor_stream() -> dict:
    """In-memory store only: forward pending corridor stream records to the alert engine."""
    if get_settings().store_backend != "LOCAL":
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


def _publish_sqs(pings: list[dict]) -> dict:
    from common.aws_clients import get_sqs_client
    url = get_settings().telemetry_queue_url
    if not url:
        raise ValueError("TELEMETRY_QUEUE_URL must be configured when INGESTION_TRANSPORT=SQS")
    sqs = get_sqs_client()
    bodies = [json.dumps(pings[i:i + PINGS_PER_MESSAGE]) for i in range(0, len(pings), PINGS_PER_MESSAGE)]
    calls = 0
    for i in range(0, len(bodies), SQS_BATCH):
        entries = [{"Id": str(j), "MessageBody": b, "MessageGroupId": MESSAGE_GROUP,
                    "MessageDeduplicationId": uuid.uuid4().hex}
                   for j, b in enumerate(bodies[i:i + SQS_BATCH])]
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
        if rec.get("eventSource") == "aws:kinesis":
            rid = rec["kinesis"]["sequenceNumber"]
            raw = base64.b64decode(rec["kinesis"]["data"]).decode("utf-8", "replace")
        else:
            rid = rec.get("messageId", "")
            raw = rec.get("body", "")
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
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
