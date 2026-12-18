"""Directional 2-12 minute arrival cone for upstream alerting."""
from __future__ import annotations

MIN_SPEED_KMH = 15.0
MIN_DIST_KM = 0.5
ETA_MIN, ETA_MAX = 2.0, 12.0


def eta_to_fog(direction: str, vehicle_km: float, speed_kmh: float,
               fog_start_km: float, fog_end_km: float) -> tuple[float | None, str]:
    if speed_kmh < MIN_SPEED_KMH:
        return None, "SUPPRESSED_PARKED"
    if direction == "NB":
        dist = fog_start_km - vehicle_km
    else:  # SB travels toward decreasing km; the fog's upstream edge is the far side of end cell
        dist = vehicle_km - (fog_end_km + 1)
    if dist <= MIN_DIST_KM:
        return round(dist, 2), "ALREADY_IN_OR_PAST"
    eta = round(dist / speed_kmh * 60.0, 2)
    if ETA_MIN <= eta <= ETA_MAX:
        return eta, "ALERT_ELIGIBLE"
    return eta, "OUTSIDE_ETA_WINDOW"


def upstream_range(direction: str, start_km: float, end_km: float) -> tuple[float, float]:
    """GSI1 sort-key range for upstream vehicles (max 12 min at 150 km/h = 30 km)."""
    if direction == "NB":
        return max(0.0, start_km - 30.0), max(0.0, start_km - 0.5)
    return min(60.0, end_km + 1.5), min(60.0, end_km + 31.0)
