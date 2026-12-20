"""Directional 2-12 minute arrival cone for upstream alerting."""
from __future__ import annotations

from core.geometry import CELL_COUNT

MIN_SPEED_KMH = 15.0
MAX_SPEED_KMH = 250.0
MIN_DIST_KM = 0.5
ETA_MIN, ETA_MAX = 2.0, 12.0
MAX_UPSTREAM_KM = (ETA_MAX / 60.0) * MAX_SPEED_KMH  # 50 km at 250 km/h


def distance_to_fog(direction: str, vehicle_km: float,
                    fog_start_km: float, fog_end_km: float) -> float:
    if direction == "NB":
        return fog_start_km - vehicle_km
    # SB travels toward decreasing km; the fog's upstream edge is the far side of end cell
    return vehicle_km - (fog_end_km + 1)


def eta_to_fog(direction: str, vehicle_km: float, speed_kmh: float,
               fog_start_km: float, fog_end_km: float) -> tuple[float | None, str]:
    if speed_kmh < MIN_SPEED_KMH:
        return None, "SUPPRESSED_PARKED"
    dist = distance_to_fog(direction, vehicle_km, fog_start_km, fog_end_km)
    if dist <= MIN_DIST_KM:
        return round(dist, 2), "ALREADY_IN_OR_PAST"
    eta = round(dist / speed_kmh * 60.0, 2)
    if ETA_MIN <= eta <= ETA_MAX:
        return eta, "ALERT_ELIGIBLE"
    return eta, "OUTSIDE_ETA_WINDOW"


def upstream_range(direction: str, start_km: float, end_km: float) -> tuple[float, float]:
    """GSI1 sort-key range for upstream vehicles covering MAX_SPEED_KMH over ETA_MAX."""
    max_km = float(CELL_COUNT)
    if direction == "NB":
        return max(0.0, start_km - MAX_UPSTREAM_KM), max(0.0, start_km - MIN_DIST_KM)
    return min(max_km, end_km + 1.0 + MIN_DIST_KM), min(max_km, end_km + 1.0 + MAX_UPSTREAM_KM)
