"""Telemetry batch -> vehicle state + per-cell stats -> scores -> corridors."""
from __future__ import annotations

import math

from common import stream_adapter
from common.clock import now_ms
from common.metrics import emit_metric
from common.store import get_table
from core.corridor_merger import merge_corridors
from core.geometry import CELL_COUNT, snap_ping
from core.scorer import INCIDENT_OWN_RATIO, MIN_VEHICLES, baseline_for, score_cell_v2

SAMPLE_WINDOW_MS = 180_000
FRESH_MS = 90_000
CELL_TTL_S, VEH_TTL_S = 3600, 600
DIRS = ("NB", "SB")


def _stats(samples: dict, now: int) -> tuple[float, float, int]:
    spds = [s["spd"] for s in samples.values() if now - s["ts_ms"] <= SAMPLE_WINDOW_MS]
    if not spds:
        return 0.0, 0.0, 0
    mu = sum(spds) / len(spds)
    sd = math.sqrt(sum((x - mu) ** 2 for x in spds) / len(spds))
    return mu, sd, len(spds)


def _blank_cell(direction: str, k: int) -> dict:
    return {"corridor_dir": f"NH44#{direction}", "km_index": k, "mean_speed_kmh": 0.0,
            "std_speed_kmh": 0.0, "unique_vehicles": 0, "vehicle_samples": {},
            "baseline_speed_kmh": baseline_for(k), "fog_score": 0.0, "classification": "CLEAR",
            "signals": {"s_drop": 0.0, "s_bidir": 0.0, "s_crawl": 0.0, "s_spread": 0.0},
            "last_ping_ms": 0, "updated_ms": 0, "ttl_epoch": 0}


def load_cells(direction: str) -> dict[int, dict]:
    return {int(c["km_index"]): c for c in get_table("cells").query(f"NH44#{direction}")}


def apply_corridors(cells_by_dir: dict[str, dict[int, dict]], now: int) -> list[dict]:
    """Run the merger for both directions, persist corridors, stamp CONFIRMED_FOG on cells."""
    ctab, cells_tab = get_table("corridors"), get_table("cells")
    written = []
    for d in DIRS:
        cells = cells_by_dir[d]
        existing = [c for c in ctab.query(f"NH44#{d}") if c["status"] == "CONFIRMED_FOG"]
        updates = merge_corridors(d, cells, existing, now)
        confirmed: set[int] = set()
        for corr in updates:
            corr["ttl_epoch"] = now // 1000 + 86400
            ctab.put_item(corr)
            written.append(corr)
            if corr["status"] == "CONFIRMED_FOG":
                confirmed.update(range(int(corr["start_km"]), int(corr["end_km"]) + 1))
        for k, c in cells.items():
            want = c["classification"]
            if k in confirmed and want in ("SUSPECT_FOG", "CONFIRMED_FOG"):
                want = "CONFIRMED_FOG"
            elif want == "CONFIRMED_FOG":
                want = "SUSPECT_FOG" if c["fog_score"] >= 0.55 else "CLEAR"
            if want != c["classification"]:
                c["classification"] = want
                cells_tab.put_item(c)
    active = sum(1 for c in written if c["status"] == "CONFIRMED_FOG")
    emit_metric("ActiveCorridors", active, unit="Count")
    return written


def lambda_handler(event, context):
    now = now_ms()
    items, failed = stream_adapter.extract_pings(event)
    vtab, cells_tab = get_table("vehicles"), get_table("cells")
    cells_by_dir = {d: load_cells(d) for d in DIRS}
    touched: set[tuple[str, int]] = set()
    rejected = out_of_order = aggregated = 0
    vids = list(dict.fromkeys(str(p["vehicle_id"]) for _, p in items if isinstance(p, dict) and p.get("vehicle_id")))
    latest_ts: dict[str, int] = {
        str(v["vehicle_id"]): int(v["updated_ms"])
        for v in vtab.batch_get([(f"VEH#{vid}", "LATEST") for vid in vids])
    }

    for item_id, p in items:
        try:
            snap, status = snap_ping(float(p["lat"]), float(p["lon"]), float(p["heading_deg"]))
            vid, spd, raw_ts = str(p["vehicle_id"]), float(p["speed_kmh"]), float(p["ts_ms"])
        except (KeyError, TypeError, ValueError):
            failed.append(item_id)
            continue
        if snap is None or not (math.isfinite(spd) and math.isfinite(raw_ts)):
            rejected += 1
            continue
        ts = int(raw_ts)
        if ts < latest_ts.get(vid, -1):  # a delayed report must not move the car back in time
            out_of_order += 1
            continue
        latest_ts[vid] = ts
        aggregated += 1
        d, k = snap["direction"], snap["km_index"]
        vtab.put_item({"pk": f"VEH#{vid}", "sk": "LATEST", "gsi1_pk": f"DIR#NH44#{d}",
                       "gsi1_sk": snap["exact_km"], "vehicle_id": vid, "corridor_dir": snap["corridor_dir"],
                       "exact_km": snap["exact_km"], "km_index": k, "lat": float(p["lat"]),
                       "lon": float(p["lon"]), "speed_kmh": spd, "heading_deg": float(p["heading_deg"]),
                       "updated_ms": ts, "ttl_epoch": now // 1000 + VEH_TTL_S})
        for dd in DIRS:  # a vehicle lives in one cell only
            for kk, c in cells_by_dir[dd].items():
                if vid in c.get("vehicle_samples", {}) and (dd, kk) != (d, k):
                    del c["vehicle_samples"][vid]
                    touched.add((dd, kk))
        cell = cells_by_dir[d].setdefault(k, _blank_cell(d, k))
        cell["vehicle_samples"][vid] = {"spd": spd, "ts_ms": ts}
        cell["last_ping_ms"] = max(int(cell.get("last_ping_ms", 0)), ts)
        touched.add((d, k))

    if touched:
        _rescore(cells_by_dir, touched, now)
        for d, k in _expand(touched):
            if k in cells_by_dir[d]:
                cells_tab.put_item(cells_by_dir[d][k])
        apply_corridors(cells_by_dir, now)

    emit_metric("PingsAggregated", aggregated)
    emit_metric("PingsOffCorridor", rejected)
    emit_metric("PingsOutOfOrder", out_of_order)
    emit_metric("PoisonRecords", len(failed))
    return stream_adapter.build_batch_failure_response(failed)


def _expand(touched: set[tuple[str, int]]) -> set[tuple[str, int]]:
    out = set()
    for d, k in touched:
        for dk in range(-2, 3):
            if 0 <= k + dk < CELL_COUNT:
                out.add((d, k + dk))
                out.add(("SB" if d == "NB" else "NB", k + dk))
    return out


def _rescore(cells_by_dir: dict, touched: set, now: int) -> None:
    stats = {}
    for d in DIRS:
        for k, c in cells_by_dir[d].items():
            stats[(d, k)] = _stats(c.get("vehicle_samples", {}), now)

    def slow(d: str, k: int) -> bool:
        mu, _, n = stats.get((d, k), (0.0, 0.0, 0))
        return n >= MIN_VEHICLES and mu / baseline_for(k) < INCIDENT_OWN_RATIO

    for d, k in _expand(touched):
        c = cells_by_dir[d].get(k)
        if not c or now - int(c.get("last_ping_ms", 0)) > FRESH_MS:
            continue  # stale cells are owned by the decay sweeper
        opp = "SB" if d == "NB" else "NB"
        mu, sd, n = stats[(d, k)]
        omu, _, on = stats.get((opp, k), (0.0, 0.0, 0))
        nb = sum(1 for dk in (-2, -1, 1, 2) if slow(d, k + dk))
        res = score_cell_v2(mu, sd, n, baseline_for(k), omu, on, baseline_for(k), nb)
        c.update(mean_speed_kmh=round(mu, 2), std_speed_kmh=round(sd, 2), unique_vehicles=n,
                 baseline_speed_kmh=baseline_for(k), fog_score=res["score"],
                 classification=res["classification"], signals=res["signals"], updated_ms=now,
                 ttl_epoch=now // 1000 + CELL_TTL_S,
                 vehicle_samples={v: s for v, s in c["vehicle_samples"].items()
                                  if now - s["ts_ms"] <= SAMPLE_WINDOW_MS})
