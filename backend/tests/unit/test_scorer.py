import pytest

from core.scorer import score_cell_v2

CASES = [
    ((90, 4.0, 5, 90, 88, 5, 90, 0), 0.0000, "CLEAR"),
    ((18, 3.0, 6, 20, 19, 6, 20, 0), 0.0000, "TOLL_NORMAL"),
    ((6, 4.0, 5, 90, 92, 5, 90, 1), 0.3500, "INCIDENT_ONE_LANE"),
    ((24, 3.0, 5, 90, 88, 5, 90, 3), 0.6630, "INCIDENT_ONE_LANE"),
    ((24, 3.5, 5, 90, 25, 5, 90, 3), 0.9630, "SUSPECT_FOG"),
    ((38, 4.5, 5, 90, 36, 5, 90, 3), 0.8765, "SUSPECT_FOG"),
    ((22, 3.0, 5, 90, 0, 1, 90, 3), 0.7953, "SUSPECT_FOG"),
    ((24, 3.0, 5, 90, 24, 5, 90, 0), 0.7830, "SUSPECT_FOG"),
    ((5, 16.0, 5, 90, 6, 5, 90, 3), 0.7500, "JAM_STOP_AND_GO"),
    ((20, 1.0, 2, 90, 20, 5, 90, 3), 0.0000, "CLEAR"),
]


@pytest.mark.parametrize("args,score,cls", CASES)
def test_score_cell_v2(args, score, cls):
    r = score_cell_v2(*args)
    assert r["score"] == pytest.approx(score, abs=1e-4)
    assert r["classification"] == cls
    assert set(r["signals"]) == {"s_drop", "s_bidir", "s_crawl", "s_spread"}
