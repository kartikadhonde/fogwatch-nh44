from core.corridor_merger import merge_corridors

T0 = 1766187000000


def cells(rng, speed=24.0, score=0.96):
    return {k: {"fog_score": score, "classification": "SUSPECT_FOG", "mean_speed_kmh": speed} for k in rng}


def test_short_runs_not_confirmed():
    assert merge_corridors("NB", cells(range(10, 11)), [], T0) == []
    assert merge_corridors("NB", cells(range(10, 12)), [], T0) == []


def test_dense_corridor():
    [c] = merge_corridors("NB", cells(range(28, 35)), [], T0)
    assert (c["start_km"], c["end_km"], c["cell_count"], c["severity"]) == (28, 34, 7, "DENSE")
    assert c["status"] == "CONFIRMED_FOG" and c["corridor_id"] == "FOG-NB-28-1766187000"


def test_moderate_corridor():
    [c] = merge_corridors("NB", cells(range(30, 34), speed=36.0, score=0.88), [], T0)
    assert c["severity"] == "MODERATE"


def test_expansion_keeps_identity():
    [c] = merge_corridors("NB", cells(range(28, 35)), [], T0)
    [c2] = merge_corridors("NB", cells(range(26, 36)), [c], T0 + 60_000)
    assert c2["corridor_id"] == c["corridor_id"] and c2["created_ms"] == T0
    assert (c2["start_km"], c2["end_km"]) == (26, 35)


def test_disjoint_runs_distinct_ids():
    out = merge_corridors("NB", {**cells(range(10, 13)), **cells(range(40, 44))}, [], T0)
    assert len(out) == 2 and len({c["corridor_id"] for c in out}) == 2


def test_hysteresis_hold_then_clear():
    [c] = merge_corridors("NB", cells(range(28, 35)), [], T0)
    [held] = merge_corridors("NB", cells(range(28, 35), score=0.58), [c], T0 + 1)
    assert held["status"] == "CONFIRMED_FOG"
    [gone] = merge_corridors("NB", cells(range(28, 35), score=0.35), [held], T0 + 2)
    assert gone["status"] == "CLEARED"
