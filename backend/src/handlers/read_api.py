"""GET endpoints for the command center."""
from __future__ import annotations

import logging

from common.clock import now_ms
from common.config import get_settings
from common.http_envelope import error_response, ok_response
from common.metrics import COUNTERS
from common.store import get_table

DIRS = ("NB", "SB")
CORRIDOR_STATUSES = ("CONFIRMED_FOG", "CLEARED")
VEHICLE_FRESH_MS = 180_000  # same freshness rule as the alert engine
CELL_STALE_MS = 90_000
log = logging.getLogger("fogwatch.read_api")


class BadQueryError(ValueError):
    pass


def _dirs(q: dict) -> tuple[str, ...]:
    raw = q.get("direction")
    if raw is None or raw == "":
        return DIRS
    d = str(raw).upper()
    if d not in DIRS:
        raise BadQueryError(f"direction must be one of {DIRS}")
    return (d,)


def _parse_limit(q: dict) -> int:
    raw = q.get("limit")
    if raw is None or raw == "":
        return 50
    try:
        val = int(raw)
    except (TypeError, ValueError) as exc:
        raise BadQueryError("limit must be an integer between 1 and 200") from exc
    return max(1, min(200, val))


def get_corridors(q):
    status = q.get("status")
    if status is not None and status != "" and status not in CORRIDOR_STATUSES:
        raise BadQueryError(f"status must be one of {CORRIDOR_STATUSES}")
    out = []
    for d in _dirs(q):
        out += get_table("corridors").query(f"NH44#{d}")
    if status:
        out = [c for c in out if c["status"] == status]
    out.sort(key=lambda c: -int(c["updated_ms"]))
    return {"corridors": out}


def get_cells(q):
    now = now_ms()
    out = []
    for d in _dirs(q):
        for c in get_table("cells").query(f"NH44#{d}"):
            c.pop("vehicle_samples", None)
            c["stale"] = (now - int(c.get("last_ping_ms", 0))) > CELL_STALE_MS
            out.append(c)
    return {"cells": out}


def get_vehicles(q):
    out, now = [], now_ms()
    for d in _dirs(q):
        out += [v for v in get_table("vehicles").query_gsi1(f"DIR#NH44#{d}", 0.0, 61.0)
                if now - int(v.get("updated_ms", 0)) <= VEHICLE_FRESH_MS]
    return {"vehicles": out}


def get_alerts(q):
    limit = _parse_limit(q)
    rows = get_table("vehicles").query("ALERT_LOG#NH44", descending=True, limit=limit)
    return {"alerts": rows}


def _counters_view() -> dict:
    s = get_settings()
    if s.store_backend == "DYNAMODB" or s.ingestion_transport != "LOCAL":
        return {}
    return dict(COUNTERS)


def _summary_from(corrs: list[dict], cells: list[dict], vehicles: list[dict], alerts_total: int) -> dict:
    active = [c for c in corrs if c["status"] == "CONFIRMED_FOG"]
    return {
        "active_corridors": len(active),
        "active_fog_km": sum(int(c["cell_count"]) for c in active),
        "alerts_total": alerts_total,
        "vehicles_tracked": len(vehicles),
        "cells_reporting": sum(1 for c in cells if int(c["unique_vehicles"]) > 0),
        "counters": _counters_view(),
    }


def get_summary(q):
    corrs = get_corridors({"status": "CONFIRMED_FOG"})["corridors"]
    cells = get_cells({})["cells"]
    vehicles = get_vehicles({})["vehicles"]
    alerts_total = len(get_table("vehicles").query("ALERT_LOG#NH44"))
    return _summary_from(corrs, cells, vehicles, alerts_total)


def get_snapshot(q):
    limit = _parse_limit(q)
    corrs = get_corridors({})["corridors"]
    cells = get_cells({})["cells"]
    vehicles = get_vehicles({})["vehicles"]
    all_alerts = get_table("vehicles").query("ALERT_LOG#NH44", descending=True)
    return {
        "health": get_health({}),
        "corridors": corrs,
        "cells": cells,
        "vehicles": vehicles,
        "alerts": all_alerts[:limit],
        "summary": _summary_from(corrs, cells, vehicles, len(all_alerts)),
    }


def get_health(q):
    s = get_settings()
    store_name = "dynamodb" if s.store_backend == "DYNAMODB" else "in-memory"
    return {"status": "ok", "region": s.aws_region, "transport": s.ingestion_transport, "store": store_name}


ROUTES = {
    "/api/v1/health": get_health, "/api/v1/corridors": get_corridors, "/api/v1/cells": get_cells,
    "/api/v1/vehicles": get_vehicles, "/api/v1/alerts": get_alerts, "/api/v1/metrics/summary": get_summary,
    "/api/v1/snapshot": get_snapshot,
}


def lambda_handler(event, context):
    raw_path = (event.get("rawPath") or "").rstrip("/") or "/"
    fn = ROUTES.get(raw_path)
    if not fn:
        return error_response("NOT_FOUND", f"no route {event.get('rawPath')}", 404, event=event)
    try:
        return ok_response(fn(event.get("queryStringParameters") or {}), event=event)
    except BadQueryError as exc:
        return error_response("INVALID_QUERY", str(exc), 400, event=event)
    except Exception:  # pragma: no cover
        log.exception("read_api failed for %s", raw_path)
        return error_response("INTERNAL", "Internal server error", 500, event=event)
