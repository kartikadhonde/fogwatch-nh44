"""Merge contiguous fog cells into stable corridors with hysteresis."""
from __future__ import annotations

from core.scorer import SUSPECT_THRESHOLD

CONFIRM_SCORE = 0.72
CONFIRM_MIN_CELLS = 3
HOLD_SCORE = SUSPECT_THRESHOLD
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


def make_corridor_id(direction: str, start_km: int, now_ms: int,
                     taken: set[str] | None = None) -> str:
    base = f"FOG-{direction}-{start_km}-{now_ms // 1000}"
    if not taken or base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def merge_corridors(direction: str, cells: dict[int, dict], existing: list[dict],
                    now_ms: int, known_ids: set[str] | None = None) -> list[dict]:
    """cells: km_index -> {fog_score, classification, mean_speed_kmh}.
    existing: currently active (CONFIRMED_FOG) corridors for this direction.
    known_ids: optional set of all existing/cleared corridor IDs to avoid same-second collisions.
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
        avg_spd = sum(cells[k]["mean_speed_kmh"] for k in ks) / len(ks) if ks else 0.0
        conf = sum(cells[k]["fog_score"] for k in ks) / len(ks) if ks else 0.0
        return {"start_km": s, "end_km": e, "cell_count": e - s + 1,
                "reporting_cell_count": len(ks),
                "avg_speed_kmh": round(avg_spd, 2), "confidence": round(conf, 4),
                "severity": "DENSE" if avg_spd <= DENSE_MAX_KMH else "MODERATE"}

    taken: set[str] = set(known_ids or ())
    taken.update(c["corridor_id"] for c in existing)

    out: list[dict] = []
    used: set[str] = set()
    claimed_origin: list[tuple[int, int, str]] = []
    for s, e in confirm_runs:
        matches = sorted(
            [c for c in existing if c["corridor_id"] not in used
             and int(c["start_km"]) <= e + 1 and int(c["end_km"]) >= s - 1],
            key=lambda c: (int(c.get("created_ms", 0)), -int(c.get("cell_count", 0)), c["corridor_id"]),
        )
        match = matches[0] if matches else None
        split_from = None
        if match is None:
            for os_, oe_, oid in claimed_origin:
                if os_ <= e + 1 and oe_ >= s - 1:
                    split_from = oid
                    break

        # Preserve prior extent cells that remain in a hold run (shrink & held-adjacent hysteresis).
        eff_s, eff_e = s, e
        if matches:
            for m in matches:
                ms, me = int(m["start_km"]), int(m["end_km"])
                for hs, he in hold_runs:
                    if hs <= eff_e + 1 and he >= eff_s - 1 and hs <= me and he >= ms:
                        eff_s = min(eff_s, max(hs, ms))
                        eff_e = max(eff_e, min(he, me))

        if match:
            base = dict(match)
            used.add(match["corridor_id"])
            claimed_origin.append((int(match["start_km"]), int(match["end_km"]), match["corridor_id"]))
        else:
            cid = make_corridor_id(direction, eff_s, now_ms, taken)
            taken.add(cid)
            base = {
                "corridor_dir": f"NH44#{direction}",
                "corridor_id": cid,
                "created_ms": now_ms,
            }
            if split_from:
                base["split_from"] = split_from

        merged_from = list(dict.fromkeys(
            list(base.get("merged_from") or []) + [a["corridor_id"] for a in matches[1:]]
        ))
        if merged_from:
            base["merged_from"] = merged_from
        base.update(stats(eff_s, eff_e), status="CONFIRMED_FOG", updated_ms=now_ms)
        base.pop("cleared_reason", None)
        out.append(base)
        for absorbed in matches[1:]:
            used.add(absorbed["corridor_id"])
            claimed_origin.append((int(absorbed["start_km"]), int(absorbed["end_km"]), match["corridor_id"]))
            cleared = dict(absorbed)
            cleared.update(status="CLEARED", cleared_reason="MERGED", updated_ms=now_ms)
            out.append(cleared)

    for c in existing:
        if c["corridor_id"] in used:
            continue
        held = next(((s, e) for s, e in hold_runs if s <= int(c["end_km"]) and e >= int(c["start_km"])), None)
        upd = dict(c)
        if held:  # hysteresis: keep the confirmed extent while it decays, refresh stats
            st = stats(int(c["start_km"]), int(c["end_km"]))
            upd.update(confidence=st["confidence"], avg_speed_kmh=st["avg_speed_kmh"],
                       reporting_cell_count=st["reporting_cell_count"],
                       severity=st["severity"], status="CONFIRMED_FOG", updated_ms=now_ms)
        else:
            upd.update(status="CLEARED", cleared_reason="RECOVERED", updated_ms=now_ms)
        out.append(upd)
    return out
