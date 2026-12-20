"""NH-44 polyline geometry: chainage <-> lat/lon and directional ping snapping."""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

EARTH_R_KM = 6371.0088
CELL_COUNT = 60
SNAP_TOLERANCE_KM = 0.150
BEARING_TOLERANCE_DEG = 45.0

_ANCHOR_PATHS = [
    Path(__file__).resolve().parent / "nh44_anchors.json",
    Path(__file__).resolve().parents[3] / "contracts" / "nh44_anchors.json",
]


@lru_cache(maxsize=1)
def _contract() -> dict:
    for p in _ANCHOR_PATHS:
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    raise FileNotFoundError("nh44_anchors.json not found")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R_KM * math.asin(math.sqrt(min(1.0, max(0.0, h))))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


ANCHORS: list[tuple[float, float]] = [(a["lat"], a["lon"]) for a in _contract()["anchors"]]
_RAW_POLYLINE = _contract().get("polyline")
POLYLINE: list[tuple[float, float]] = (
    [(float(p[0]), float(p[1])) for p in _RAW_POLYLINE] if _RAW_POLYLINE else ANCHORS
)
SEG_LEN: list[float] = [haversine_km(*POLYLINE[i], *POLYLINE[i + 1]) for i in range(len(POLYLINE) - 1)]
SEG_START: list[float] = [sum(SEG_LEN[:i]) for i in range(len(SEG_LEN))]
SEG_BRG: list[float] = [bearing_deg(*POLYLINE[i], *POLYLINE[i + 1]) for i in range(len(POLYLINE) - 1)]
TOTAL_KM: float = sum(SEG_LEN)


def chainage_to_lat_lon(km: float) -> tuple[float, float, float]:
    """Return (lat, lon, northbound_bearing_deg) at a chainage along the polyline."""
    km = max(0.0, min(TOTAL_KM, km))
    for i, start in enumerate(SEG_START):
        if km <= start + SEG_LEN[i] or i == len(SEG_LEN) - 1:
            t = (km - start) / SEG_LEN[i] if SEG_LEN[i] else 0.0
            (la1, lo1), (la2, lo2) = POLYLINE[i], POLYLINE[i + 1]
            return la1 + (la2 - la1) * t, lo1 + (lo2 - lo1) * t, SEG_BRG[i]
    raise AssertionError("unreachable")


def _project(lat: float, lon: float) -> tuple[float, float, int]:
    """Project onto the polyline with a local equirectangular frame. Returns (exact_km, offset_km, seg)."""
    best = (math.inf, 0.0, 0)
    for i in range(len(SEG_LEN)):
        (la1, lo1), (la2, lo2) = POLYLINE[i], POLYLINE[i + 1]
        kx = math.cos(math.radians((la1 + la2) / 2)) * EARTH_R_KM * math.pi / 180
        ky = EARTH_R_KM * math.pi / 180
        bx, by = (lo2 - lo1) * kx, (la2 - la1) * ky
        px, py = (lon - lo1) * kx, (lat - la1) * ky
        seg2 = bx * bx + by * by
        t = max(0.0, min(1.0, (px * bx + py * by) / seg2)) if seg2 else 0.0
        d = math.hypot(px - t * bx, py - t * by)
        if d < best[0]:
            best = (d, SEG_START[i] + t * SEG_LEN[i], i)
    return best[1], best[0], best[2]


def _angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return 360.0 - d if d > 180.0 else d


def snap_ping(lat: float, lon: float, heading_deg: float) -> tuple[dict | None, str]:
    """Snap a ping to (direction, exact_km, km_index). Returns (snap, status)."""
    exact_km, offset_km, seg = _project(lat, lon)
    if offset_km > SNAP_TOLERANCE_KM:
        return None, "OFF_HIGHWAY"
    diff = _angle_diff(heading_deg, SEG_BRG[seg])
    if diff <= BEARING_TOLERANCE_DEG:
        direction = "NB"
    elif diff >= 180.0 - BEARING_TOLERANCE_DEG:
        direction = "SB"
    else:
        return None, "WRONG_BEARING"
    exact_km = round(exact_km, 6)  # ENG-08: kill float drift on exact boundaries
    if exact_km < 0.0 or exact_km >= CELL_COUNT:
        return None, "OUT_OF_CORRIDOR_RANGE"
    return {
        "direction": direction,
        "corridor_dir": f"NH44#{direction}",
        "exact_km": exact_km,
        "km_index": int(math.floor(exact_km)),
        "offset_m": round(offset_km * 1000, 1),
    }, "OK"


def corridor_polyline() -> list[list[float]]:
    return [[la, lo] for la, lo in POLYLINE]
