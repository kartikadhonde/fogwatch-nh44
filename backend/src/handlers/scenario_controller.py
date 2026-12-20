"""POST /api/v1/scenarios/run and /reset."""
from __future__ import annotations

import logging

from common import stream_adapter
from common.clock import now_ms
from common.config import get_settings
from common.http_envelope import error_response, ok_response, parse_json_body
from common.metrics import reset_metrics
from common.store import OUTBOX, get_table
from core.simulator import SCENARIOS, build_scenario

log = logging.getLogger("fogwatch.scenarios")


def reset_all() -> dict:
    """Key-addressed reset (no Scan): every partition is derived from known keys."""
    cells, corrs, vt = get_table("cells"), get_table("corridors"), get_table("vehicles")
    reset_ts = now_ms()
    vt.put_item({"pk": "META#NH44", "sk": "RESET", "reset_epoch_ms": reset_ts,
                 "ttl_epoch": reset_ts // 1000 + 3600})
    n = {"cells": 0, "corridors": 0, "dedup": 0, "vehicles": 0, "alerts": 0}
    for d in ("NB", "SB"):
        for c in corrs.query(f"NH44#{d}"):
            n["dedup"] += vt.delete_partition(f"DEDUP#{c['corridor_id']}")
        n["corridors"] += corrs.delete_partition(f"NH44#{d}")
        n["cells"] += cells.delete_partition(f"NH44#{d}")
        veh_keys = [(v["pk"], v["sk"]) for v in vt.query_gsi1(f"DIR#NH44#{d}", -1.0, 1000.0)]
        n["vehicles"] += vt.delete_items(veh_keys)
    n["alerts"] = vt.delete_partition("ALERT_LOG#NH44")
    corrs.drain_stream()
    s = get_settings()
    if s.store_backend == "LOCAL" and s.ingestion_transport == "LOCAL":
        OUTBOX.clear()
        reset_metrics()
    return n


def lambda_handler(event, context):
    path = (event.get("rawPath") or "").rstrip("/") or "/"
    if path == "/api/v1/scenarios/reset":
        try:
            return ok_response({"reset": True, "deleted": reset_all()}, event=event)
        except Exception:  # reset is idempotent, so a retry finishes the job
            log.exception("reset failed")
            return error_response("SERVICE_UNAVAILABLE", "Reset did not finish, press Reset again", 503, event=event)
    if path != "/api/v1/scenarios/run":
        return error_response("NOT_FOUND", f"no route {event.get('rawPath')}", 404, event=event)
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response("INVALID_JSON", str(exc), 400, event=event)
    sid = body.get("scenario_id")
    if sid not in SCENARIOS:
        return error_response("UNKNOWN_SCENARIO", f"scenario_id must be one of {SCENARIOS}", 400,
                              {"allowed": SCENARIOS}, event=event)
    pings = build_scenario(sid, now_ms())
    try:
        res = stream_adapter.publish_pings(pings)
    except Exception:
        log.exception("scenario publish failed")
        return error_response("SERVICE_UNAVAILABLE", "Telemetry queue unavailable, retry shortly", 503, event=event)
    return ok_response({"scenario_id": sid, "pings_sent": len(pings), **res}, event=event)
