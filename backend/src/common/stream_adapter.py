"""Transport-agnostic telemetry publish / unpack.

LOCAL (default, no AWS): publish_pings() delivers an SQS-shaped batch straight to the
fog aggregator in-process, then forwards FogCorridors stream records (filtered like the
SAM FilterCriteria) to the alert engine. extract_pings() understands SQS and Kinesis
record shapes so the same handlers work once SQS/KINESIS transports are wired up.
"""
from __future__ import annotations

import base64
import json
import uuid

from common.config import get_settings

SQS_BATCH = 10


def corridor_stream_filter(record: dict) -> bool:
    """Mirror of the SAM FilterCriteria on the FogCorridors stream."""
    img = (record.get("dynamodb") or {}).get("NewImage") or {}
    return record.get("eventName") in ("INSERT", "MODIFY") and img.get("status") == "CONFIRMED_FOG"


def _sqs_event(pings: list[dict]) -> dict:
    return {"Records": [{"messageId": str(uuid.uuid4()), "eventSource": "aws:sqs",
                         "body": json.dumps(p)} for p in pings]}


def deliver_corridor_stream() -> dict:
    from common.store import get_table
    from handlers import alert_engine
    recs = [r for r in get_table("corridors").drain_stream() if corridor_stream_filter(r)]
    if not recs:
        return {"batchItemFailures": []}
    return alert_engine.lambda_handler({"Records": recs}, None)


def publish_pings(pings: list[dict]) -> dict:
    transport = get_settings().ingestion_transport
    if transport != "LOCAL":
        raise NotImplementedError(f"transport {transport} not enabled in local build")
    from handlers import fog_aggregator
    failed = 0
    for i in range(0, len(pings), 500):  # aggregator works in chunks like a batching window
        res = fog_aggregator.lambda_handler(_sqs_event(pings[i:i + 500]), None)
        failed += len(res.get("batchItemFailures", []))
    deliver_corridor_stream()
    return {"published": len(pings) - failed, "failed": failed}


def extract_pings(event: dict) -> tuple[list[tuple[str, dict]], list[str]]:
    """Returns ([(item_id, ping)], [failed_item_ids])."""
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
            ping = json.loads(raw)
            if not isinstance(ping, dict):
                raise ValueError("not an object")
            good.append((rid, ping))
        except (ValueError, TypeError):
            bad.append(rid)
    return good, bad


def build_batch_failure_response(failed_ids: list[str]) -> dict:
    return {"batchItemFailures": [{"itemIdentifier": fid} for fid in failed_ids]}
