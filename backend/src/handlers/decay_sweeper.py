"""1-minute sweep: decay stale cells (no pings for 90 s) and re-evaluate corridor hysteresis."""
from __future__ import annotations

from common import stream_adapter
from common.clock import now_ms
from common.metrics import emit_metric
from common.store import get_table
from core.scorer import SUSPECT_THRESHOLD
from handlers.fog_aggregator import DIRS, apply_corridors, load_cells

STALE_MS = 90_000
DECAY = 0.60


def lambda_handler(event, context):
    now = now_ms()
    tab = get_table("cells")
    cells_by_dir = {d: load_cells(d) for d in DIRS}
    decayed = 0
    for d in DIRS:
        for c in cells_by_dir[d].values():
            if c["fog_score"] <= 0 or now - int(c["last_ping_ms"]) <= STALE_MS:
                continue
            c["fog_score"] = round(c["fog_score"] * DECAY, 4)
            if c["fog_score"] < SUSPECT_THRESHOLD and c["classification"] in ("SUSPECT_FOG", "CONFIRMED_FOG"):
                c["classification"] = "CLEAR"
            c["updated_ms"] = now  # last_ping_ms deliberately untouched
            tab.put_item(c)
            decayed += 1
    written = apply_corridors(cells_by_dir, now)
    stream_adapter.deliver_corridor_stream()
    emit_metric("CellsDecayed", decayed)
    return {"decayed": decayed, "corridors_updated": len(written)}
