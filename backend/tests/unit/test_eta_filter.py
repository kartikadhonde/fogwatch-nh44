import pytest

from core.eta_filter import eta_to_fog


@pytest.mark.parametrize("d,km,spd,eta,status", [
    ("NB", 17.0, 85.0, 7.76, "ALERT_ELIGIBLE"),
    ("NB", 18.0, 0.0, None, "SUPPRESSED_PARKED"),
    ("NB", 3.0, 85.0, 17.65, "OUTSIDE_ETA_WINDOW"),
    ("NB", 27.0, 85.0, 0.71, "OUTSIDE_ETA_WINDOW"),
    ("SB", 48.0, 90.0, 8.0, "ALERT_ELIGIBLE"),
    ("SB", 20.0, 90.0, -16.0, "ALREADY_IN_OR_PAST"),
])
def test_eta(d, km, spd, eta, status):
    got_eta, got_status = eta_to_fog(d, km, spd, 28, 35)
    assert got_status == status
    assert got_eta == (None if eta is None else pytest.approx(eta, abs=0.01))
