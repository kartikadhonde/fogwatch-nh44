"""1-minute sweep: decay stale cells (no pings for 90 s) and re-evaluate corridor hysteresis."""
from __future__ import annotations

from common import stream_adapter
from common.clock import now_ms
from common.metrics import emit_metric
from common.store import ConditionalCheckFailedException, get_table
from core.scorer import SUSPECT_THRESHOLD
from handlers.fog_aggregator import DIRS, apply_corridors, load_cells

STALE_MS = 90_000
DECAY = 0.60


def lambda_handler(event, context):
    now = now_ms()
    tab, ctab = get_table("cells"), get_table("corridors")
    cells_by_dir = {d: load_cells(d) for d in DIRS}
    decayed = 0
    for d in DIRS:
        for k, c in list(cells_by_dir[d].items()):
            orig_ping = int(c["last_ping_ms"])
            if c["fog_score"] <= 0 or now - orig_ping <= STALE_MS:
                continue
            cand = dict(c)
            cand["fog_score"] = round(cand["fog_score"] * DECAY, 4)
            if cand["fog_score"] < SUSPECT_THRESHOLD and cand["classification"] in ("SUSPECT_FOG", "CONFIRMED_FOG"):
                cand["classification"] = "CLEAR"
            cand["updated_ms"] = now  # last_ping_ms deliberately untouched
            try:
                tab.put_item(cand, expected_last_ping_ms=orig_ping)
            except ConditionalCheckFailedException:
                # FogAggregator just received a fresh ping for this cell; reload so merger uses it
                fresh = tab.get_item(f"NH44#{d}", k)
                if fresh:
                    cells_by_dir[d][k] = fresh
                continue
            cells_by_dir[d][k] = cand
            decayed += 1
    written = apply_corridors(cells_by_dir, now)
    signal_lost = 0
    for corr in written:
        if corr["status"] != "CLEARED" or corr.get("cleared_reason") != "RECOVERED":
            continue
        d = corr["corridor_dir"].split("#")[1]
        in_range = [cells_by_dir[d][k] for k in range(int(corr["start_km"]), int(corr["end_km"]) + 1)
                    if k in cells_by_dir[d]]
        if in_range and all(now - int(c["last_ping_ms"]) > STALE_MS for c in in_range):
            corr["cleared_reason"] = "SIGNAL_LOST"
            ctab.put_item(corr)
            signal_lost += 1
    stream_adapter.deliver_corridor_stream()
    emit_metric("CellsDecayed", decayed)
    if signal_lost:
        emit_metric("CorridorsClearedSignalLost", signal_lost)
    return {"decayed": decayed, "corridors_updated": len(written)}
