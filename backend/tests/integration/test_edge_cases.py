"""Regression tests for the edge cases from edge_cases_audit.md (3.1, 2.1, 2.2, 2.6, 2.7, 2.8, 2.9, 1.1, 1.2)."""
import json

import pytest

from common import clock, stream_adapter
from common.store import get_table
from core.scorer import score_cell_v2
from core.simulator import make_ping
from handlers import alert_engine, read_api, scenario_controller, telemetry_ingest


def post(fn, path, body):
    return fn({"rawPath": path, "body": json.dumps(body)}, None)


def run(sid):
    r = post(scenario_controller.lambda_handler, "/api/v1/scenarios/run", {"scenario_id": sid})
    assert r["statusCode"] == 200, r["body"]


def alerts():
    return get_table("vehicles").query("ALERT_LOG#NH44")


def nb_corridor():
    return next(c for c in get_table("corridors").query("NH44#NB") if c["status"] == "CONFIRMED_FOG")


# --- 3.1 zero-visibility fog (< 10 km/h) -------------------------------------------------------

def test_zero_visibility_fog_both_ways_is_fog_not_jam():
    r = score_cell_v2(6, 2.0, 5, 90, 6, 5, 90, 3)
    assert r["classification"] == "SUSPECT_FOG" and r["score"] >= 0.72  # strong enough to confirm


@pytest.mark.parametrize("args,cls", [
    ((1, 1.0, 5, 90, 1, 5, 90, 3), "JAM_STOP_AND_GO"),     # fully stopped both ways
    ((6, 2.0, 5, 90, 6, 1, 90, 3), "JAM_STOP_AND_GO"),     # one side only, no opposing evidence
    ((5, 16.0, 5, 90, 6, 5, 90, 3), "JAM_STOP_AND_GO"),    # stop-and-go spread
    ((6, 2.0, 5, 90, 92, 5, 90, 3), "INCIDENT_ONE_LANE"),  # opposing lane flowing
])
def test_slow_non_fog_patterns_stay_excluded(args, cls):
    assert score_cell_v2(*args)["classification"] == cls


# --- 2.1 / 2.6 ingest validation ---------------------------------------------------------------

def _ping(**over):
    p = make_ping("CAR-TEST-1", "NB", 20.0, 80.0, clock.now_ms())
    p.update(over)
    return p


@pytest.mark.parametrize("over,reason", [
    ({"ts_ms": float("nan")}, "BAD_TS_MS"),
    ({"ts_ms": float("inf")}, "BAD_TS_MS"),
    ({"speed_kmh": float("nan")}, "BAD_SPEED_KMH"),
    ({"ts_ms": 0}, "STALE_TS"),
    ({"vehicle_id": "X" * 65}, "BAD_VEHICLE_ID"),
])
def test_ingest_rejects_bad_values(over, reason):
    r = post(telemetry_ingest.lambda_handler, "/api/v1/telemetry/batch", {"pings": [_ping(), _ping(**over)]})
    body = json.loads(r["body"])["data"]
    assert r["statusCode"] == 202 and body["accepted"] == 1
    assert body["rejections"] == [{"index": 1, "reason": reason}]


def test_ingest_rejects_future_timestamp():
    assert telemetry_ingest.validate_ping(_ping(ts_ms=clock.now_ms() + 60_000)) == "FUTURE_TS"
    assert telemetry_ingest.validate_ping(_ping(ts_ms=clock.now_ms() + 10_000)) is None  # small skew is fine


# --- 2.2 out-of-order reports ------------------------------------------------------------------

def test_delayed_report_does_not_move_vehicle_back():
    now = clock.now_ms()
    stream_adapter.publish_pings([make_ping("CAR-OOO-1", "NB", 20.5, 80.0, now)])
    stream_adapter.publish_pings([make_ping("CAR-OOO-1", "NB", 10.5, 80.0, now - 20_000)])  # older, arrives late
    v = get_table("vehicles").get_item("VEH#CAR-OOO-1", "LATEST")
    assert int(v["km_index"]) == 20 and int(v["updated_ms"]) == now
    cell10 = get_table("cells").get_item("NH44#NB", 10)
    assert cell10 is None or "CAR-OOO-1" not in cell10.get("vehicle_samples", {})


# --- 2.9 SNS failure must not swallow the alert ------------------------------------------------

def test_sns_failure_releases_dedup_lock(monkeypatch):
    def boom(alert):
        raise RuntimeError("SNS throttled")

    monkeypatch.setattr(alert_engine, "publish", boom)
    run("DENSE_FOG_KARNAL")
    corr = nb_corridor()
    assert alerts() == []
    assert get_table("vehicles").query(f"DEDUP#{corr['corridor_id']}") == []  # nothing left blocking a retry

    monkeypatch.undo()
    assert alert_engine.process_corridor(corr, clock.now_ms()) == 3  # the retry delivers all three


# --- 1.1 / 1.2 vehicles that stopped reporting -------------------------------------------------

def test_stale_vehicles_are_not_alerted_or_shown():
    run("DENSE_FOG_KARNAL")
    corr = nb_corridor()
    get_table("vehicles").delete_partition(f"DEDUP#{corr['corridor_id']}")
    clock.advance(200_000)  # every vehicle has been silent for > 3 min
    assert alert_engine.process_corridor(corr, clock.now_ms()) == 0
    r = read_api.lambda_handler({"rawPath": "/api/v1/vehicles", "queryStringParameters": None}, None)
    assert json.loads(r["body"])["data"]["vehicles"] == []


# --- 2.7 queue outage returns a clean 503 envelope ---------------------------------------------

def test_publish_failure_returns_503(monkeypatch):
    def down(pings):
        raise stream_adapter.PublishError("SQS rejected 2 messages after 3 attempts")

    monkeypatch.setattr(stream_adapter, "publish_pings", down)
    for fn, path, body in [(telemetry_ingest.lambda_handler, "/api/v1/telemetry/batch", {"pings": [_ping()]}),
                           (scenario_controller.lambda_handler, "/api/v1/scenarios/run",
                            {"scenario_id": "DENSE_FOG_KARNAL"})]:
        r = post(fn, path, body)
        assert r["statusCode"] == 503 and r["headers"]["Access-Control-Allow-Origin"] == "*"
        assert json.loads(r["body"])["error"]["code"] == "SERVICE_UNAVAILABLE"


# --- 2.8 AWS clients fail fast -----------------------------------------------------------------

def test_aws_clients_use_short_timeouts():
    pytest.importorskip("boto3")
    from common import aws_clients
    cfg = aws_clients.get_sqs_client().meta.config
    assert (cfg.connect_timeout, cfg.read_timeout) == (5, 10)
