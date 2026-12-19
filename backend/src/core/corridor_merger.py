"""Merge contiguous fog cells into stable corridors with hysteresis."""
from __future__ import annotations

CONFIRM_SCORE = 0.72
CONFIRM_MIN_CELLS = 3
HOLD_SCORE = 0.55
HOLD_MIN_CELLS = 2
DENSE_MAX_KMH = 30.0
FOG_CLASSES = {"SUSPECT_FOG", "CONFIRMED_FOG"}


def _runs(indices: list[int]) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    for k in sorted(indices):
        if runs and k == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], k)
        else:
            runs.append((k, k))
    return runs


def make_corridor_id(direction: str, start_km: int, now_ms: int) -> str:
    return f"FOG-{direction}-{start_km}-{now_ms // 1000}"


def merge_corridors(direction: str, cells: dict[int, dict], existing: list[dict], now_ms: int) -> list[dict]:
    """cells: km_index -> {fog_score, classification, mean_speed_kmh}.
    existing: currently active (CONFIRMED_FOG) corridors for this direction.
    Returns corridor items to upsert (new, updated, or CLEARED)."""
    def fog_ok(k: int, thr: float) -> bool:
        c = cells.get(k)
        return bool(c) and c["classification"] in FOG_CLASSES and c["fog_score"] >= thr

    confirm_runs = [r for r in _runs([k for k in cells if fog_ok(k, CONFIRM_SCORE)])
                    if r[1] - r[0] + 1 >= CONFIRM_MIN_CELLS]
    hold_runs = [r for r in _runs([k for k in cells if fog_ok(k, HOLD_SCORE)])
                 if r[1] - r[0] + 1 >= HOLD_MIN_CELLS]

    def stats(s: int, e: int) -> dict:
        ks = [k for k in range(s, e + 1) if k in cells]
        avg_spd = sum(cells[k]["mean_speed_kmh"] for k in ks) / len(ks)
        conf = sum(cells[k]["fog_score"] for k in ks) / len(ks)
        return {"start_km": s, "end_km": e, "cell_count": e - s + 1,
                "avg_speed_kmh": round(avg_spd, 2), "confidence": round(conf, 4),
                "severity": "DENSE" if avg_spd <= DENSE_MAX_KMH else "MODERATE"}

    out: list[dict] = []
    used: set[str] = set()
    for s, e in confirm_runs:
        matches = [c for c in existing if c["corridor_id"] not in used
                   and c["start_km"] <= e + 1 and c["end_km"] >= s - 1]
        match = matches[0] if matches else None
        base = dict(match) if match else {
            "corridor_dir": f"NH44#{direction}",
            "corridor_id": make_corridor_id(direction, s, now_ms),
            "created_ms": now_ms,
        }
        if match:
            used.add(match["corridor_id"])
        base.update(stats(s, e), status="CONFIRMED_FOG", updated_ms=now_ms)
        base.pop("cleared_reason", None)
        out.append(base)
        for absorbed in matches[1:]:
            used.add(absorbed["corridor_id"])
            cleared = dict(absorbed)
            cleared.update(status="CLEARED", cleared_reason="MERGED", updated_ms=now_ms)
            out.append(cleared)

    for c in existing:
        if c["corridor_id"] in used:
            continue
        held = next(((s, e) for s, e in hold_runs if s <= c["end_km"] and e >= c["start_km"]), None)
        upd = dict(c)
        if held:  # hysteresis: keep the confirmed extent while it decays, refresh stats
            st = stats(int(c["start_km"]), int(c["end_km"]))
            upd.update(confidence=st["confidence"], avg_speed_kmh=st["avg_speed_kmh"],
                       severity=st["severity"], status="CONFIRMED_FOG", updated_ms=now_ms)
        else:
            upd.update(status="CLEARED", cleared_reason="RECOVERED", updated_ms=now_ms)
        out.append(upd)
    return out
