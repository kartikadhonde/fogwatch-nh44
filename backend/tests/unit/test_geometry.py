import math

import pytest

from core.geometry import TOTAL_KM, chainage_to_lat_lon, snap_ping


def test_total_length():
    assert abs(TOTAL_KM - 60.723) < 0.05


@pytest.mark.parametrize("km", [0.0, 15.19, 25.0, 33.45, 40.55, 59.5])
def test_round_trip_nb(km):
    lat, lon, brg = chainage_to_lat_lon(km)
    snap, status = snap_ping(lat, lon, brg)
    assert status == "OK"
    assert snap["direction"] == "NB"
    assert abs(snap["exact_km"] - km) < 0.01
    assert snap["km_index"] == int(math.floor(km))


def test_exact_boundary_km25():
    lat, lon, brg = chainage_to_lat_lon(25.0)
    assert snap_ping(lat, lon, brg)[0]["km_index"] == 25


def test_reverse_bearing_is_sb():
    lat, lon, brg = chainage_to_lat_lon(33.45)
    snap, status = snap_ping(lat, lon, (brg + 180) % 360)
    assert status == "OK" and snap["direction"] == "SB"


def test_wrong_bearing():
    lat, lon, brg = chainage_to_lat_lon(33.45)
    assert snap_ping(lat, lon, (brg + 90) % 360) == (None, "WRONG_BEARING")


def test_off_highway():
    lat, lon, brg = chainage_to_lat_lon(15.19)
    assert snap_ping(lat, lon + 0.0031, brg) == (None, "OFF_HIGHWAY")


def test_out_of_range():
    lat, lon, brg = chainage_to_lat_lon(60.5)
    assert snap_ping(lat, lon, brg) == (None, "OUT_OF_CORRIDOR_RANGE")


def test_real_nh44_karnal_flyover_alignment():
    # Real NH-44 Karnal bypass flyover point snaps cleanly; old sparse anchor ~1.6 km west does not.
    snap, status = snap_ping(29.68591, 77.00542, 10.0)
    assert status == "OK"
    assert snap["offset_m"] < 20.0
    assert snap_ping(29.68735, 76.98877, 10.0) == (None, "OFF_HIGHWAY")
