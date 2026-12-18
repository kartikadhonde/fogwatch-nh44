"""Transport-agnostic telemetry publish / unpack (LOCAL in-process or SQS)."""
from __future__ import annotations

import base64
import json
import uuid

from common.config import aws_client, get_settings
from common.http_envelope import from_dynamodb_stream_image

SQS_BATCH = 10
SQS_MSG_PINGS = 250


def corridor_stream_filter(record: dict) -> bool:
    """Mirror of the CloudFormation FilterCriteria on the FogCorridors stream."""
    img = from_dynamodb_stream_image((record.get("dynamodb") or {}).get("NewImage"))
    return record.get("eventName") in ("INSERT", "MODIFY") and img.get("status") == "CONFIRMED_FOG"


def _sqs_event(pings: list[dict]) -> dict:
    return {"Records": [{"messageId": str(uuid.uuid4()), "eventSource": "aws:sqs",
                         "body": json.dumps(p)} for p in pings]}


def deliver_corridor_stream() -> dict:
    if get_settings().store_backend != "LOCAL":
        return {"batchItemFailures": []}
    from common.store import get_table
    from handlers import alert_engine
    recs = [r for r in get_table("corridors").drain_stream() if corridor_stream_filter(r)]
    if not recs:
        return {"batchItemFailures": []}
    return alert_engine.lambda_handler({"Records": recs}, None)


def publish_pings(pings: list[dict]) -> dict:
    s = get_settings()
    transport = s.ingestion_transport
    if transport == "LOCAL":
        from handlers import fog_aggregator
        failed = 0
        for i in range(0, len(pings), 500):  # aggregator works in chunks like a batching window
            res = fog_aggregator.lambda_handler(_sqs_event(pings[i:i + 500]), None)
            failed += len(res.get("batchItemFailures", []))
        deliver_corridor_stream()
        return {"published": len(pings) - failed, "failed": failed}
    if transport == "SQS":
        if not s.telemetry_queue_url:
            raise ValueError("TELEMETRY_QUEUE_URL must be configured when INGESTION_TRANSPORT=SQS")
        sqs = aws_client("sqs", s.aws_region, max_pool=16)
        is_fifo = s.telemetry_queue_url.endswith(".fifo")
        messages = [pings[i:i + SQS_MSG_PINGS] for i in range(0, len(pings), SQS_MSG_PINGS)]
        failed_pings = 0
        for i in range(0, len(messages), SQS_BATCH):
            chunk = messages[i:i + SQS_BATCH]
            entries = []
            for j, batch_pings in enumerate(chunk):
                entry = {"Id": str(j), "MessageBody": json.dumps(batch_pings)}
                if is_fifo:
                    entry["MessageGroupId"] = "NH44"
                    entry["MessageDeduplicationId"] = uuid.uuid4().hex
                entries.append(entry)
            resp = sqs.send_message_batch(QueueUrl=s.telemetry_queue_url, Entries=entries)
            failed_ids = {f["Id"] for f in resp.get("Failed", [])}
            failed_pings += sum(len(chunk[int(fid)]) for fid in failed_ids)
        return {"published": len(pings) - failed_pings, "failed": failed_pings}
    raise NotImplementedError(f"transport {transport} not enabled")


def extract_pings(event: dict) -> tuple[list[tuple[str, dict]], list[str]]:
    """Returns ([(item_id, ping)], [failed_item_ids]). Accepts single-ping dicts or batched lists."""
    good, bad = [], []
    for rec in event.get("Records", []):
        src = rec.get("eventSource", "")
        if src == "aws:kinesis":
            rid = rec["kinesis"]["sequenceNumber"]
            raw = base64.b64decode(rec["kinesis"]["data"]).decode("utf-8", "replace")
        else:
            rid = rec.get("messageId", "")
            raw = rec.get("body", "")
        try:
            payload = json.loads(raw)
            if isinstance(payload, dict):
                good.append((rid, payload))
            elif isinstance(payload, list) and all(isinstance(p, dict) for p in payload):
                for ping in payload:
                    good.append((rid, ping))
            else:
                raise ValueError("payload must be an object or list of objects")
        except (ValueError, TypeError):
            bad.append(rid)
    return good, bad


def build_batch_failure_response(failed_ids: list[str]) -> dict:
    return {"batchItemFailures": [{"itemIdentifier": fid} for fid in failed_ids]}
