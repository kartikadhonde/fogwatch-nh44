"""Regression tests for the edge cases from edge_cases_audit.md (3.1, 2.1, 2.2, 2.6, 2.7, 2.8, 2.9, 1.1, 1.2)."""
import json

import pytest

from common import clock, metrics, store, stream_adapter
from common.store import get_table
from core.corridor_merger import merge_corridors
from core.scorer import score_cell_v2
from core.simulator import make_ping
from handlers import alert_engine, decay_sweeper, read_api, scenario_controller, telemetry_ingest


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


# --- 1.3 / 1.4 single stopped or slow car beside normal traffic --------------------------------

@pytest.mark.parametrize("mean,std", [
    (72.0, 36.0),  # 1 stopped (0) + 4 normal (90)
    (77.0, 26.0),  # 1 sleepy (25) + 4 normal (90)
])
def test_single_outlier_car_in_flowing_traffic_is_clear(mean, std):
    r = score_cell_v2(mean, std, 5, 90, 90, 5, 90, 0)
    assert r["classification"] == "CLEAR" and r["score"] < 0.05


# --- 2.4 signal-lost clearance vs recovery -----------------------------------------------------

def test_decay_marks_signal_lost_reason():
    run("DENSE_FOG_KARNAL")
    clock.advance(100_000)
    decay_sweeper.lambda_handler({}, None)
    clock.advance(60_000)
    decay_sweeper.lambda_handler({}, None)
    corrs = get_table("corridors").query("NH44#NB")
    assert corrs and all(c["status"] == "CLEARED" and c["cleared_reason"] == "SIGNAL_LOST" for c in corrs)


# --- 2.11 conditional decay prevents overwriting fresh ping ------------------------------------

def test_conditional_put_guards_last_ping_ms():
    tbl = get_table("cells")
    tbl.put_item({"corridor_dir": "NH44#NB", "km_index": 30, "last_ping_ms": 2000, "fog_score": 0.9})
    with pytest.raises(store.ConditionalCheckFailedException):
        tbl.put_item({"corridor_dir": "NH44#NB", "km_index": 30, "last_ping_ms": 1000, "fog_score": 0.54},
                     expected_last_ping_ms=1000)
    assert tbl.get_item("NH44#NB", 30)["fog_score"] == pytest.approx(0.9)


# --- 3.7 / 3.9 corridor merge absorbs duplicate and hold refreshes severity --------------------

def test_merge_clears_absorbed_corridor_and_hold_refreshes_severity():
    c1 = {"corridor_dir": "NH44#NB", "corridor_id": "C1", "start_km": 20, "end_km": 22,
          "status": "CONFIRMED_FOG", "severity": "DENSE", "avg_speed_kmh": 20.0, "created_ms": 1}
    c2 = {"corridor_dir": "NH44#NB", "corridor_id": "C2", "start_km": 24, "end_km": 26,
          "status": "CONFIRMED_FOG", "severity": "DENSE", "avg_speed_kmh": 20.0, "created_ms": 2}
    bridged = {k: {"fog_score": 0.9, "classification": "SUSPECT_FOG", "mean_speed_kmh": 24.0}
               for k in range(20, 27)}
    out = merge_corridors("NB", bridged, [c1, c2], 10_000)
    by_id = {c["corridor_id"]: c for c in out}
    assert by_id["C1"]["status"] == "CONFIRMED_FOG" and (by_id["C1"]["start_km"], by_id["C1"]["end_km"]) == (20, 26)
    assert by_id["C2"]["status"] == "CLEARED" and by_id["C2"]["cleared_reason"] == "MERGED"

    lifting = {k: {"fog_score": 0.60, "classification": "SUSPECT_FOG", "mean_speed_kmh": 38.0}
               for k in range(20, 23)}
    [held] = merge_corridors("NB", lifting, [c1], 20_000)
    assert held["status"] == "CONFIRMED_FOG" and held["severity"] == "MODERATE"
    assert held["avg_speed_kmh"] == pytest.approx(38.0)


# --- 2.5 SQS body byte-size split & 2.13 local reset clears outbox/metrics ---------------------

def test_sqs_pack_respects_byte_limit(monkeypatch):
    monkeypatch.setattr(stream_adapter, "MAX_SQS_BODY_BYTES", 300)
    bodies = stream_adapter._pack_sqs_bodies([_ping(vehicle_id=f"CAR-{i}") for i in range(6)])
    assert len(bodies) >= 2
    assert all(len(b.encode("utf-8")) <= 300 for b in bodies)


def test_local_reset_clears_outbox_and_counters():
    run("DENSE_FOG_KARNAL")
    assert store.OUTBOX and metrics.COUNTERS
    scenario_controller.reset_all()
    assert store.OUTBOX == [] and metrics.COUNTERS == {}


def test_pings_aggregated_excludes_out_of_order_and_off_highway():
    now = clock.now_ms()
    stream_adapter.publish_pings([
        make_ping("CAR-M-1", "NB", 20.5, 80.0, now),
        make_ping("CAR-M-1", "NB", 19.5, 80.0, now - 10_000),  # out of order
        {"vehicle_id": "OFF-1", "lat": 29.5, "lon": 77.5, "heading_deg": 0.0, "speed_kmh": 80.0, "ts_ms": now},
    ])
    assert metrics.COUNTERS["PingsAggregated"] == 1
    assert metrics.COUNTERS["PingsOutOfOrder"] == 1
    assert metrics.COUNTERS["PingsOffCorridor"] == 1
