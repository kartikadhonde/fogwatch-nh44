"""Telemetry batch -> vehicle state + per-cell stats -> scores -> corridors."""
from __future__ import annotations

import logging
import math
from collections.abc import Callable

from common import stream_adapter
from common.clock import now_ms
from common.metrics import emit_metric
from common.store import ConditionalCheckFailedException, get_table
from core.corridor_merger import merge_corridors
from core.geometry import CELL_COUNT, snap_ping
from core.scorer import INCIDENT_OWN_RATIO, MIN_VEHICLES, SUSPECT_THRESHOLD, baseline_for, score_cell_v2
from handlers.telemetry_ingest import validate_ping_shape

SAMPLE_WINDOW_MS = 180_000
FRESH_MS = 90_000
MAX_SAMPLES_PER_CELL = 500
CELL_TTL_S, VEH_TTL_S = 3600, 600
DIRS = ("NB", "SB")
log = logging.getLogger("fogwatch.aggregator")


def _stats(samples: dict, now: int) -> tuple[float, float, int]:
    spds = [s["spd"] for s in samples.values() if now - s["ts_ms"] <= SAMPLE_WINDOW_MS]
    if not spds:
        return 0.0, 0.0, 0
    mu = sum(spds) / len(spds)
    sd = math.sqrt(sum((x - mu) ** 2 for x in spds) / len(spds))
    return mu, sd, len(spds)


def _trim_samples(samples: dict, now: int) -> tuple[dict, bool]:
    fresh = {v: s for v, s in samples.items() if now - s["ts_ms"] <= SAMPLE_WINDOW_MS}
    if len(fresh) <= MAX_SAMPLES_PER_CELL:
        return fresh, False
    newest = sorted(fresh.items(), key=lambda kv: int(kv[1]["ts_ms"]), reverse=True)[:MAX_SAMPLES_PER_CELL]
    return dict(newest), True


def _blank_cell(direction: str, k: int) -> dict:
    return {"corridor_dir": f"NH44#{direction}", "km_index": k, "mean_speed_kmh": 0.0,
            "std_speed_kmh": 0.0, "unique_vehicles": 0, "vehicle_samples": {},
            "baseline_speed_kmh": baseline_for(k), "fog_score": 0.0, "classification": "CLEAR",
            "signals": {"s_drop": 0.0, "s_bidir": 0.0, "s_crawl": 0.0, "s_spread": 0.0},
            "last_ping_ms": 0, "updated_ms": 0, "rev": 0, "ttl_epoch": 0}


def load_cells(direction: str) -> dict[int, dict]:
    return {int(c["km_index"]): c for c in get_table("cells").query(f"NH44#{direction}")}


def _migrate_dedup(vtab, src_id: str, dst_id: str, now: int) -> None:
    if not src_id or src_id == dst_id:
        return
    for row in vtab.query(f"DEDUP#{src_id}"):
        try:
            vtab.put_item(
                {
                    "pk": f"DEDUP#{dst_id}",
                    "sk": row["sk"],
                    "corridor_id": dst_id,
                    "vehicle_id": row["vehicle_id"],
                    "alert_id": row.get("alert_id", ""),
                    "sent_ms": row.get("sent_ms", now),
                    "ttl_epoch": max(int(row.get("ttl_epoch", 0)), now // 1000 + 7200),
                },
                if_not_exists=True,
            )
        except ConditionalCheckFailedException:
            pass


def _put_cell_cas(cells_tab, cell: dict, orig_rev: int) -> bool:
    cand = dict(cell)
    cand["rev"] = orig_rev + 1
    try:
        cells_tab.put_item(cand, expected_rev=orig_rev)
        cell["rev"] = orig_rev + 1
        return True
    except ConditionalCheckFailedException:
        return False


def apply_corridors(
    cells_by_dir: dict[str, dict[int, dict]],
    now: int,
    stale_reason_fn: Callable[[str, dict, dict[int, dict]], str | None] | None = None,
) -> list[dict]:
    """Run the merger for both directions, persist corridors, stamp CONFIRMED_FOG on cells."""
    ctab, cells_tab, vtab = get_table("corridors"), get_table("cells"), get_table("vehicles")
    written = []
    for d in DIRS:
        cells = cells_by_dir[d]
        all_corrs = ctab.query(f"NH44#{d}")
        existing = [c for c in all_corrs if c["status"] == "CONFIRMED_FOG"]
        existing_by_id = {c["corridor_id"]: c for c in existing}
        known_ids = {c["corridor_id"] for c in all_corrs}
        updates = merge_corridors(d, cells, existing, now, known_ids=known_ids)
        confirmed: set[int] = set()
        for corr in updates:
            if corr["status"] == "CLEARED" and corr.get("cleared_reason") == "RECOVERED" and stale_reason_fn:
                override = stale_reason_fn(d, corr, cells)
                if override:
                    corr["cleared_reason"] = override
            if corr["status"] == "CONFIRMED_FOG":
                old = existing_by_id.get(corr["corridor_id"])
                old_merged = set(old.get("merged_from") or []) if old else set()
                for src in corr.get("merged_from") or []:
                    if src not in old_merged:
                        _migrate_dedup(vtab, src, corr["corridor_id"], now)
                if old is None and corr.get("split_from"):
                    _migrate_dedup(vtab, corr["split_from"], corr["corridor_id"], now)
                confirmed.update(range(int(corr["start_km"]), int(corr["end_km"]) + 1))
            corr["ttl_epoch"] = now // 1000 + 86400
            ctab.put_item(corr)
            written.append(corr)
        for k, c in cells.items():
            want = c["classification"]
            if k in confirmed and want in ("SUSPECT_FOG", "CONFIRMED_FOG"):
                want = "CONFIRMED_FOG"
            elif want == "CONFIRMED_FOG":
                want = "SUSPECT_FOG" if c["fog_score"] >= SUSPECT_THRESHOLD else "CLEAR"
            if want != c["classification"]:
                orig_rev = int(c.get("rev", 0))
                cand = dict(c)
                cand["classification"] = want
                cand["rev"] = orig_rev + 1
                try:
                    cells_tab.put_item(cand, expected_rev=orig_rev)
                    c["classification"] = want
                    c["rev"] = orig_rev + 1
                except ConditionalCheckFailedException:
                    fresh = cells_tab.get_item(f"NH44#{d}", k)
                    if fresh:
                        cells[k] = fresh
    active = sum(1 for c in written if c["status"] == "CONFIRMED_FOG")
    emit_metric("ActiveCorridors", active, unit="Count")
    return written


def _load_reset_epoch_ms(vtab) -> int:
    meta = vtab.get_item("META#NH44", "RESET")
    return int(meta.get("reset_epoch_ms", 0)) if meta else 0


def lambda_handler(event, context):
    now = now_ms()
    items, failed = stream_adapter.extract_pings(event)
    vtab, cells_tab = get_table("vehicles"), get_table("cells")
    reset_epoch_ms = _load_reset_epoch_ms(vtab)
    cells_by_dir = {d: load_cells(d) for d in DIRS}
    orig_revs: dict[tuple[str, int], int] = {
        (d, k): int(c.get("rev", 0))
        for d, cmap in cells_by_dir.items()
        for k, c in cmap.items()
    }
    touched: set[tuple[str, int]] = set()
    rejected = out_of_order = aggregated = poison_pings = expired = dropped_reset = capped = 0
    vids = list(dict.fromkeys(
        p["vehicle_id"] for _, p in items
        if isinstance(p, dict) and isinstance(p.get("vehicle_id"), str) and p["vehicle_id"]
    ))
    latest_ts: dict[str, int] = {
        str(v["vehicle_id"]): int(v["updated_ms"])
        for v in vtab.batch_get([(f"VEH#{vid}", "LATEST") for vid in vids])
    }

    for _item_id, p in items:
        shape_err = validate_ping_shape(p)
        if shape_err:
            # Drop single invalid ping instead of failing an entire packed 50-ping SQS message.
            poison_pings += 1
            log.warning("dropping invalid ping in aggregator: %s", shape_err)
            continue
        vid, spd, ts = p["vehicle_id"], float(p["speed_kmh"]), int(p["ts_ms"])
        if reset_epoch_ms and ts < reset_epoch_ms:
            dropped_reset += 1
            continue
        if now - ts > SAMPLE_WINDOW_MS:
            expired += 1
            continue
        snap, _status = snap_ping(float(p["lat"]), float(p["lon"]), float(p["heading_deg"]))
        if snap is None:
            rejected += 1
            continue
        ts_eff = min(ts, now)
        if ts_eff < latest_ts.get(vid, -1):  # a delayed report must not move the car back in time
            out_of_order += 1
            continue
        latest_ts[vid] = ts_eff
        aggregated += 1
        d, k = snap["direction"], snap["km_index"]
        vtab.put_item({"pk": f"VEH#{vid}", "sk": "LATEST", "gsi1_pk": f"DIR#NH44#{d}",
                       "gsi1_sk": snap["exact_km"], "vehicle_id": vid, "corridor_dir": snap["corridor_dir"],
                       "exact_km": snap["exact_km"], "km_index": k, "lat": float(p["lat"]),
                       "lon": float(p["lon"]), "speed_kmh": spd, "heading_deg": float(p["heading_deg"]),
                       "updated_ms": ts_eff, "ttl_epoch": now // 1000 + VEH_TTL_S})
        for dd in DIRS:  # a vehicle lives in one cell only
            for kk, c in cells_by_dir[dd].items():
                if vid in c.get("vehicle_samples", {}) and (dd, kk) != (d, k):
                    del c["vehicle_samples"][vid]
                    touched.add((dd, kk))
        cell = cells_by_dir[d].setdefault(k, _blank_cell(d, k))
        orig_revs.setdefault((d, k), 0)
        # If the cell had gone stale, drop pre-stale samples so one ping cannot resurrect old fog.
        prev_ping = int(cell.get("last_ping_ms", 0))
        if prev_ping and now - prev_ping > FRESH_MS:
            cell["vehicle_samples"] = {
                sv: ss for sv, ss in cell.get("vehicle_samples", {}).items()
                if now - int(ss["ts_ms"]) <= FRESH_MS
            }
        cell["vehicle_samples"][vid] = {"spd": spd, "ts_ms": ts_eff}
        cell["last_ping_ms"] = max(prev_ping, ts_eff)
        cell["last_decay_ms"] = None
        touched.add((d, k))

    if touched:
        modified, capped = _rescore(cells_by_dir, touched, now)
        for d, k in modified:
            c = cells_by_dir[d][k]
            if not _put_cell_cas(cells_tab, c, orig_revs.get((d, k), 0)):
                for _attempt in range(3):
                    fresh = cells_tab.get_item(f"NH44#{d}", k)
                    if not fresh:
                        break
                    # Re-merge new vehicle samples if decay_sweeper incremented rev concurrently.
                    merged_samples = dict(fresh.get("vehicle_samples", {}))
                    for vid, sample in c.get("vehicle_samples", {}).items():
                        prev_s = merged_samples.get(vid)
                        if not prev_s or int(sample["ts_ms"]) >= int(prev_s["ts_ms"]):
                            merged_samples[vid] = sample
                    fresh["vehicle_samples"] = merged_samples
                    fresh["last_ping_ms"] = max(int(fresh.get("last_ping_ms", 0)), int(c.get("last_ping_ms", 0)))
                    fresh["last_decay_ms"] = None
                    cells_by_dir[d][k] = fresh
                    orig_revs[(d, k)] = int(fresh.get("rev", 0))
                    _rescore(cells_by_dir, {(d, k)}, now)
                    if _put_cell_cas(cells_tab, cells_by_dir[d][k], orig_revs[(d, k)]):
                        break
                else:
                    log.warning("cell %s#%s CAS conflict persisted after retries", d, k)
        apply_corridors(cells_by_dir, now)

    emit_metric("PingsAggregated", aggregated)
    emit_metric("PingsOffCorridor", rejected)
    emit_metric("PingsOutOfOrder", out_of_order)
    emit_metric("PingsExpiredInQueue", expired)
    emit_metric("PingsDroppedPostReset", dropped_reset)
    emit_metric("PoisonRecords", len(failed))
    emit_metric("PoisonPings", poison_pings)
    if capped:
        emit_metric("CellSampleCapHit", capped)
    return stream_adapter.build_batch_failure_response(failed)


def _expand(touched: set[tuple[str, int]]) -> set[tuple[str, int]]:
    out = set()
    for d, k in touched:
        for dk in range(-2, 3):
            if 0 <= k + dk < CELL_COUNT:
                out.add((d, k + dk))
                out.add(("SB" if d == "NB" else "NB", k + dk))
    return out


def _rescore(cells_by_dir: dict, touched: set, now: int) -> tuple[set[tuple[str, int]], int]:
    stats = {}
    fresh_cells: set[tuple[str, int]] = set()
    for d in DIRS:
        for k, c in cells_by_dir[d].items():
            if now - int(c.get("last_ping_ms", 0)) <= FRESH_MS:
                fresh_cells.add((d, k))
                stats[(d, k)] = _stats(c.get("vehicle_samples", {}), now)
            else:
                stats[(d, k)] = (0.0, 0.0, 0)

    def slow(d: str, k: int) -> bool:
        if (d, k) not in fresh_cells:
            return False
        mu, _, n = stats.get((d, k), (0.0, 0.0, 0))
        if n < MIN_VEHICLES or mu / baseline_for(k) >= INCIDENT_OWN_RATIO:
            return False
        prev_cls = (cells_by_dir[d].get(k) or {}).get("classification")
        return prev_cls not in ("TOLL_NORMAL", "INCIDENT_ONE_LANE")

    modified: set[tuple[str, int]] = set()
    capped = 0
    for d, k in _expand(touched):
        c = cells_by_dir[d].get(k)
        if not c or (d, k) not in fresh_cells:
            continue  # stale cells are owned by the decay sweeper
        opp = "SB" if d == "NB" else "NB"
        mu, sd, n = stats[(d, k)]
        omu, _, on = stats.get((opp, k), (0.0, 0.0, 0))
        nb = sum(1 for dk in (-2, -1, 1, 2) if slow(d, k + dk))
        res = score_cell_v2(mu, sd, n, baseline_for(k), omu, on, baseline_for(k), nb)
        trimmed, did_cap = _trim_samples(c["vehicle_samples"], now)
        if did_cap:
            capped += 1
        c.update(mean_speed_kmh=round(mu, 2), std_speed_kmh=round(sd, 2), unique_vehicles=n,
                 baseline_speed_kmh=baseline_for(k), fog_score=res["score"],
                 classification=res["classification"], signals=res["signals"], updated_ms=now,
                 ttl_epoch=now // 1000 + CELL_TTL_S, vehicle_samples=trimmed)
        modified.add((d, k))
    return modified, capped
