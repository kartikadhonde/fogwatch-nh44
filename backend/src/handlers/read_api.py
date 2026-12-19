"""GET endpoints for the command center."""
from __future__ import annotations

from common.clock import now_ms
from common.config import get_settings
from common.http_envelope import error_response, ok_response
from common.metrics import COUNTERS
from common.store import get_table

DIRS = ("NB", "SB")
VEHICLE_FRESH_MS = 180_000  # same freshness rule as the alert engine


def _dirs(q: dict) -> tuple[str, ...]:
    d = (q.get("direction") or "").upper()
    return (d,) if d in DIRS else DIRS


def get_corridors(q):
    out = []
    for d in _dirs(q):
        out += get_table("corridors").query(f"NH44#{d}")
    if q.get("status"):
        out = [c for c in out if c["status"] == q["status"]]
    out.sort(key=lambda c: -int(c["updated_ms"]))
    return {"corridors": out}


def get_cells(q):
    out = []
    for d in _dirs(q):
        for c in get_table("cells").query(f"NH44#{d}"):
            c.pop("vehicle_samples", None)
            out.append(c)
    return {"cells": out}


def get_vehicles(q):
    out, now = [], now_ms()
    for d in _dirs(q):
        out += [v for v in get_table("vehicles").query_gsi1(f"DIR#NH44#{d}", 0.0, 61.0)
                if now - int(v.get("updated_ms", 0)) <= VEHICLE_FRESH_MS]
    return {"vehicles": out}


def get_alerts(q):
    try:
        limit = max(1, min(200, int(q.get("limit", 50))))
    except ValueError:
        limit = 50
    rows = get_table("vehicles").query("ALERT_LOG#NH44")
    return {"alerts": list(reversed(rows))[:limit]}


def get_summary(q):
    corrs = get_corridors({"status": "CONFIRMED_FOG"})["corridors"]
    cells = get_cells({})["cells"]
    return {
        "active_corridors": len(corrs),
        "active_fog_km": sum(int(c["cell_count"]) for c in corrs),
        "alerts_total": len(get_table("vehicles").query("ALERT_LOG#NH44")),
        "vehicles_tracked": len(get_vehicles({})["vehicles"]),
        "cells_reporting": sum(1 for c in cells if int(c["unique_vehicles"]) > 0),
        "counters": dict(COUNTERS),
    }


def get_health(q):
    s = get_settings()
    store_name = "dynamodb" if s.store_backend == "DYNAMODB" else "in-memory"
    return {"status": "ok", "region": s.aws_region, "transport": s.ingestion_transport, "store": store_name}


ROUTES = {
    "/api/v1/health": get_health, "/api/v1/corridors": get_corridors, "/api/v1/cells": get_cells,
    "/api/v1/vehicles": get_vehicles, "/api/v1/alerts": get_alerts, "/api/v1/metrics/summary": get_summary,
}


def lambda_handler(event, context):
    fn = ROUTES.get(event.get("rawPath", ""))
    if not fn:
        return error_response("NOT_FOUND", f"no route {event.get('rawPath')}", 404, event=event)
    try:
        return ok_response(fn(event.get("queryStringParameters") or {}), event=event)
    except Exception as exc:  # pragma: no cover
        return error_response("INTERNAL", str(exc), 500, event=event)
