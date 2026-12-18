"""POST /api/v1/scenarios/run and /reset."""
from __future__ import annotations

from common import stream_adapter
from common.clock import now_ms
from common.http_envelope import error_response, ok_response, parse_json_body
from common.store import get_table
from core.simulator import SCENARIOS, build_scenario


def reset_all() -> None:
    for d in ("NB", "SB"):
        get_table("cells").delete_partition(f"NH44#{d}")
        get_table("corridors").delete_partition(f"NH44#{d}")
    vt = get_table("vehicles")
    for pk in {k[0] for k in list(vt.items)}:
        vt.delete_partition(pk)
    get_table("corridors").drain_stream()


def lambda_handler(event, context):
    path = event.get("rawPath", "")
    if path.endswith("/reset"):
        reset_all()
        return ok_response({"reset": True}, event=event)
    try:
        body = parse_json_body(event)
    except ValueError as exc:
        return error_response("INVALID_JSON", str(exc), 400, event=event)
    sid = body.get("scenario_id")
    if sid not in SCENARIOS:
        return error_response("UNKNOWN_SCENARIO", f"scenario_id must be one of {SCENARIOS}", 400,
                              {"allowed": SCENARIOS}, event=event)
    pings = build_scenario(sid, now_ms())
    res = stream_adapter.publish_pings(pings)
    return ok_response({"scenario_id": sid, "pings_sent": len(pings), **res}, event=event)
