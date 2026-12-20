"""Deterministic four-signal fog confidence engine (score_cell_v2)."""
from __future__ import annotations

import json
from pathlib import Path

W_DROP, W_BIDIR, W_CRAWL, W_SPREAD = 0.35, 0.30, 0.17, 0.18

MIN_VEHICLES = 3
DROP_FULL_RATIO, DROP_ZERO_RATIO = 0.20, 0.83      # s_drop: 1 at ratio<=0.20, 0 at >=0.83
OPP_FAST_RATIO = 0.70                               # opposing lane at/above => not fog
OPP_SLOW_FULL_RATIO = 0.45                          # opposing lane at/below => s_bidir = 1
OPP_SPARSE_PRIOR = 0.40                             # neutral prior when opposing lane < 3 vehicles
CRAWL_MIN, CRAWL_MAX, CRAWL_MAX_STD = 12.0, 42.0, 9.0
CRAWL_RAMP_LOW, CRAWL_RAMP_HIGH = 10.0, 48.0
DEAD_STOP_KMH, JAM_STD = 10.0, 14.0
FOG_CREEP_MIN_KMH = 2.0                             # below this traffic is stopped, not creeping
JAM_SCORE_CAP = 0.75
TOLL_BASELINE_MAX, TOLL_NORMAL_RATIO = 25.0, 0.65
INCIDENT_OWN_RATIO = 0.65
SUSPECT_THRESHOLD = 0.55
DEFAULT_BASELINE = 90.0


def _load_toll_cells() -> dict[int, float]:
    for p in (Path(__file__).resolve().parent / "nh44_anchors.json",
              Path(__file__).resolve().parents[3] / "contracts" / "nh44_anchors.json"):
        if p.exists():
            return {int(k): float(v) for k, v in json.loads(p.read_text(encoding="utf-8"))["toll_cells"].items()}
    return {15: 20.0}


TOLL_CELLS: dict[int, float] = _load_toll_cells()


def baseline_for(km_index: int) -> float:
    return TOLL_CELLS.get(km_index, DEFAULT_BASELINE)


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def _fog_creep(mean_speed: float, std_speed: float, opp_ratio: float | None) -> bool:
    """Zero-visibility fog: both carriageways creep steadily below 10 km/h. A dead-stop jam is
    stop-and-go (high spread), fully stopped, or confined to one side."""
    return (mean_speed >= FOG_CREEP_MIN_KMH and std_speed <= CRAWL_MAX_STD
            and opp_ratio is not None and opp_ratio <= OPP_SLOW_FULL_RATIO)


def _crawl_signal(mean_speed: float, std_speed: float) -> float:
    """Smooth trapezoid crawl signal: 1.0 on [12, 42] km/h, ramping down to 0 at 10 and 48 km/h."""
    if std_speed > CRAWL_MAX_STD:
        return 0.0
    if CRAWL_MIN <= mean_speed <= CRAWL_MAX:
        return 1.0
    if CRAWL_RAMP_LOW < mean_speed < CRAWL_MIN:
        return _clamp((mean_speed - CRAWL_RAMP_LOW) / (CRAWL_MIN - CRAWL_RAMP_LOW))
    if CRAWL_MAX < mean_speed < CRAWL_RAMP_HIGH:
        return _clamp((CRAWL_RAMP_HIGH - mean_speed) / (CRAWL_RAMP_HIGH - CRAWL_MAX))
    return 0.0


def score_cell_v2(mean_speed: float, std_speed: float, n_vehicles: int, baseline: float,
                  opp_mean: float, opp_n: int, opp_baseline: float, slow_neighbors: int) -> dict:
    """Score one cell. slow_neighbors = adjacent same-direction slow cells (0..3+)."""
    zero = {"s_drop": 0.0, "s_bidir": 0.0, "s_crawl": 0.0, "s_spread": 0.0}
    if n_vehicles < MIN_VEHICLES:
        return {"score": 0.0, "classification": "CLEAR", "signals": zero}
    ratio = mean_speed / baseline if baseline > 0 else 1.0
    is_toll = baseline <= TOLL_BASELINE_MAX
    # Bridge a toll plaza when surrounding non-toll cells are steadily fog-slow; otherwise
    # keep localized toll traffic (even peak backups) from triggering false fog alerts.
    toll_in_fog_bank = is_toll and slow_neighbors >= 2 and std_speed <= CRAWL_MAX_STD
    if is_toll and not toll_in_fog_bank:
        return {"score": 0.0, "classification": "TOLL_NORMAL", "signals": zero}

    eff_baseline = DEFAULT_BASELINE if toll_in_fog_bank else baseline
    eff_opp_baseline = DEFAULT_BASELINE if (toll_in_fog_bank and opp_baseline <= TOLL_BASELINE_MAX) else opp_baseline
    ratio = mean_speed / eff_baseline if eff_baseline > 0 else 1.0

    s_drop = _clamp((DROP_ZERO_RATIO - ratio) / (DROP_ZERO_RATIO - DROP_FULL_RATIO))
    if opp_n < MIN_VEHICLES:
        s_bidir = OPP_SPARSE_PRIOR
        opp_ratio = None
    else:
        opp_ratio = opp_mean / eff_opp_baseline if eff_opp_baseline > 0 else 1.0
        s_bidir = _clamp((OPP_FAST_RATIO - opp_ratio) / (OPP_FAST_RATIO - OPP_SLOW_FULL_RATIO))
    s_crawl = _crawl_signal(mean_speed, std_speed)
    s_spread = _clamp((slow_neighbors - 1) / 2.0)
    signals = {"s_drop": round(s_drop, 4), "s_bidir": round(s_bidir, 4),
               "s_crawl": round(s_crawl, 4), "s_spread": round(s_spread, 4)}
    score = W_DROP * s_drop + W_BIDIR * s_bidir + W_CRAWL * s_crawl + W_SPREAD * s_spread

    if opp_ratio is not None and opp_ratio >= OPP_FAST_RATIO and ratio < INCIDENT_OWN_RATIO:
        cls = "INCIDENT_ONE_LANE"
    elif (std_speed > JAM_STD and ratio < INCIDENT_OWN_RATIO) or (
        mean_speed < DEAD_STOP_KMH and not _fog_creep(mean_speed, std_speed, opp_ratio)
    ):
        cls = "JAM_STOP_AND_GO"
        score = min(score, JAM_SCORE_CAP)
    elif score >= SUSPECT_THRESHOLD:
        cls = "SUSPECT_FOG"
    else:
        cls = "CLEAR"
    return {"score": round(score, 4), "classification": cls, "signals": signals}
