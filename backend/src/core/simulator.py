"""Deterministic NH-44 telemetry scenarios for demos and tests."""
from __future__ import annotations

from core.geometry import CELL_COUNT, chainage_to_lat_lon
from core.scorer import baseline_for

SCENARIOS = [
    "NORMAL_FLOW", "BASTARA_TOLL_NORMAL", "SINGLE_LANE_CRASH", "DEAD_STOP_JAM",
    "DENSE_FOG_KARNAL", "FOG_EXPANSION", "FOG_CLEARANCE",
]
OFFSETS = [-4.0, -2.0, 0.0, 2.0, 4.0]   # population std = 2.83 km/h
JAM_SPEEDS = [0.0, 0.0, 0.0, 3.0, 40.0]  # mean 8.6, std ~15.5


def make_ping(vehicle_id: str, direction: str, km: float, speed: float, ts_ms: int) -> dict:
    lat, lon, brg = chainage_to_lat_lon(km)
    heading = brg if direction == "NB" else (brg + 180.0) % 360.0
    return {"vehicle_id": vehicle_id, "lat": round(lat, 7), "lon": round(lon, 7),
            "heading_deg": round(heading, 2), "speed_kmh": round(max(0.0, speed), 2), "ts_ms": ts_ms}


def _cell_speeds(direction: str, km: int, overrides: dict) -> list[float]:
    spec = overrides.get((direction, km))
    if isinstance(spec, list):
        return spec
    mean = spec if spec is not None else (19.0 if baseline_for(km) < 50 else 90.0)
    return [mean + o for o in OFFSETS]


def _background(overrides: dict, ts_ms: int, cells: range = range(CELL_COUNT)) -> list[dict]:
    pings = []
    for direction in ("NB", "SB"):
        for km in cells:
            for j, spd in enumerate(_cell_speeds(direction, km, overrides)):
                pings.append(make_ping(f"SIM-{direction}-{km:02d}-{j}", direction,
                                       km + 0.1 + 0.18 * j, spd, ts_ms))
    return pings


def build_scenario(scenario_id: str, ts_ms: int) -> list[dict]:
    """Each event scenario only emits traffic for the cells it concerns, so upstream
    background vehicles never pollute alert counts. NORMAL_FLOW covers all 60 cells."""
    ov: dict = {}
    extra: list[dict] = []
    cells = {"NORMAL_FLOW": range(CELL_COUNT), "BASTARA_TOLL_NORMAL": range(13, 18),
             "SINGLE_LANE_CRASH": range(38, 43), "DEAD_STOP_JAM": range(43, 50),
             "DENSE_FOG_KARNAL": range(28, 35), "FOG_EXPANSION": range(26, 36),
             "FOG_CLEARANCE": range(26, 36)}.get(scenario_id)
    if scenario_id in ("NORMAL_FLOW", "BASTARA_TOLL_NORMAL", "FOG_CLEARANCE"):
        pass
    elif scenario_id == "SINGLE_LANE_CRASH":
        ov[("NB", 40)] = 6.0
        ov[("SB", 40)] = 92.0
    elif scenario_id == "DEAD_STOP_JAM":
        for km in range(45, 48):
            ov[("NB", km)] = JAM_SPEEDS
            ov[("SB", km)] = JAM_SPEEDS
    elif scenario_id == "DENSE_FOG_KARNAL":
        for km in range(28, 35):
            ov[("NB", km)] = 24.0
            ov[("SB", km)] = 24.0
        extra = [
            make_ping("TRK-HR38-1101", "NB", 17.0, 85.0, ts_ms),
            make_ping("CAR-HR05-2202", "NB", 17.2, 85.0, ts_ms),
            make_ping("BUS-HR06-3303", "NB", 17.4, 85.0, ts_ms),
            make_ping("DHABA-TRK-4404", "NB", 18.0, 0.0, ts_ms),
            make_ping("CAR-DL3C-5505", "NB", 3.0, 85.0, ts_ms),
        ]
    elif scenario_id == "FOG_EXPANSION":
        for km in range(26, 36):
            ov[("NB", km)] = 24.0
            ov[("SB", km)] = 24.0
        extra = [make_ping("CAR-PB10-6606", "NB", 14.0, 85.0, ts_ms)]
    else:
        raise ValueError(f"unknown scenario {scenario_id}")
    return _background(ov, ts_ms, cells) + extra
