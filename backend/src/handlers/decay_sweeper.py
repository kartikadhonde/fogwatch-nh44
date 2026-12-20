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
MIN_DECAY_INTERVAL_MS = 45_000


def lambda_handler(event, context):
    now = now_ms()
    tab = get_table("cells")
    cells_by_dir = {d: load_cells(d) for d in DIRS}
    decayed = 0
    for d in DIRS:
        for k, c in list(cells_by_dir[d].items()):
            orig_ping = int(c["last_ping_ms"])
            if c["fog_score"] <= 0 or now - orig_ping <= STALE_MS:
                continue
            last_decay = c.get("last_decay_ms")
            if last_decay is not None:
                elapsed_ms = now - int(last_decay)
                if elapsed_ms < MIN_DECAY_INTERVAL_MS:
                    continue
                dt_min = max(1, round(elapsed_ms / 60_000.0))
            else:
                dt_min = max(1, round((now - orig_ping - STALE_MS) / 60_000.0))
            orig_rev = int(c.get("rev", 0))
            cand = dict(c)
            cand["fog_score"] = round(cand["fog_score"] * (DECAY ** dt_min), 4)
            if cand["fog_score"] < SUSPECT_THRESHOLD and cand["classification"] in ("SUSPECT_FOG", "CONFIRMED_FOG"):
                cand["classification"] = "CLEAR"
            cand["updated_ms"] = now  # last_ping_ms deliberately untouched
            cand["last_decay_ms"] = now
            cand["rev"] = orig_rev + 1
            try:
                tab.put_item(cand, expected_last_ping_ms=orig_ping, expected_rev=orig_rev)
            except ConditionalCheckFailedException:
                # FogAggregator just received a fresh ping for this cell; reload so merger uses it
                fresh = tab.get_item(f"NH44#{d}", k)
                if fresh:
                    cells_by_dir[d][k] = fresh
                continue
            cells_by_dir[d][k] = cand
            decayed += 1

    signal_lost = 0

    def _stale_reason(d: str, corr: dict, cmap: dict[int, dict]) -> str | None:
        nonlocal signal_lost
        in_range = [cmap[k] for k in range(int(corr["start_km"]), int(corr["end_km"]) + 1) if k in cmap]
        if in_range and all(now - int(c["last_ping_ms"]) > STALE_MS for c in in_range):
            signal_lost += 1
            return "SIGNAL_LOST"
        return None

    written = apply_corridors(cells_by_dir, now, stale_reason_fn=_stale_reason)
    stream_adapter.deliver_corridor_stream()
    emit_metric("CellsDecayed", decayed)
    if signal_lost:
        emit_metric("CorridorsClearedSignalLost", signal_lost)
    return {"decayed": decayed, "corridors_updated": len(written)}
