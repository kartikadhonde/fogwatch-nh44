"""POST /api/v1/telemetry/batch: validate pings and hand them to the stream adapter."""
from __future__ import annotations

import logging
import math

from common import stream_adapter
from common.clock import now_ms
from common.http_envelope import error_response, ok_response, parse_json_body
from common.metrics import emit_metric

MAX_PINGS = 500
REQUIRED = ("vehicle_id", "lat", "lon", "heading_deg", "speed_kmh", "ts_ms")
MAX_VEHICLE_ID_LEN = 64
MAX_PAST_MS = 300_000    # older reports can't affect the 180 s scoring window
MAX_FUTURE_MS = 30_000   # tolerate small device clock skew only
log = logging.getLogger("fogwatch.ingest")


def validate_ping(p, now: int | None = None) -> str | None:
    if not isinstance(p, dict):
        return "NOT_OBJECT"
    for f in REQUIRED:
        if f not in p:
            return f"MISSING_{f.upper()}"
    if not isinstance(p["vehicle_id"], str) or not p["vehicle_id"] or len(p["vehicle_id"]) > MAX_VEHICLE_ID_LEN:
        return "BAD_VEHICLE_ID"
    for f in REQUIRED[1:]:
        if isinstance(p[f], bool) or not isinstance(p[f], (int, float)) or not math.isfinite(p[f]):
            return f"BAD_{f.upper()}"
    if not (-90 <= p["lat"] <= 90 and -180 <= p["lon"] <= 180):
        return "BAD_COORDS"
    if not (0 <= p["speed_kmh"] <= 250) or not (0 <= p["heading_deg"] < 360):
        return "OUT_OF_RANGE"
    now = now_ms() if now is None else now
    if p["ts_ms"] < now - MAX_PAST_MS:
        return "STALE_TS"
    if p["ts_ms"] > now + MAX_FUTURE_MS:
        return "FUTURE_TS"
    return None


def lambda_handler(event, context):
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response("INVALID_JSON", str(exc), 400, event=event)
    pings = body.get("pings")
    if not isinstance(pings, list) or not 1 <= len(pings) <= MAX_PINGS:
        return error_response("INVALID_BATCH", f"pings must be a list of 1..{MAX_PINGS}", 400, event=event)
    valid, rejections, now = [], [], now_ms()
    for i, p in enumerate(pings):
        reason = validate_ping(p, now)
        if reason:
            rejections.append({"index": i, "reason": reason})
        else:
            valid.append(p)
    if valid:
        try:
            stream_adapter.publish_pings(valid)
        except Exception:
            log.exception("telemetry publish failed")
            emit_metric("PublishFailures")
            return error_response("SERVICE_UNAVAILABLE", "Telemetry queue unavailable, retry shortly", 503,
                                  event=event)
    emit_metric("PingsIngested", len(valid))
    emit_metric("PingsRejected", len(rejections))
    return ok_response({"accepted": len(valid), "rejected": len(rejections), "rejections": rejections},
                       202, event=event)
