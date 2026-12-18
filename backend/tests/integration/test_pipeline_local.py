"""End-to-end pipeline flows (local in-memory transport, no AWS)."""
import json

import pytest

from common import clock, store
from common.store import get_table
from core.simulator import build_scenario
from handlers import decay_sweeper, fog_aggregator, read_api, scenario_controller, telemetry_ingest


def post(fn, path, body):
    return fn({"rawPath": path, "body": json.dumps(body)}, None)


def get(path, q=None):
    r = read_api.lambda_handler({"rawPath": path, "queryStringParameters": q}, None)
    assert r["statusCode"] == 200
    return json.loads(r["body"])["data"]


def run(sid):
    r = post(scenario_controller.lambda_handler, "/api/v1/scenarios/run", {"scenario_id": sid})
    assert r["statusCode"] == 200, r["body"]


def confirmed():
    return [c for c in get("/api/v1/corridors")["corridors"] if c["status"] == "CONFIRMED_FOG"]


def test_e2e01_dense_fog_alerts_upstream_only():
    r = post(telemetry_ingest.lambda_handler, "/api/v1/telemetry/batch",
             {"pings": build_scenario("DENSE_FOG_KARNAL", clock.now_ms())[:500]})
    assert r["statusCode"] == 202
    run("DENSE_FOG_KARNAL")
    corrs = confirmed()
    nb = [c for c in corrs if c["corridor_dir"] == "NH44#NB"]
    assert len(nb) == 1 and (nb[0]["start_km"], nb[0]["end_km"], nb[0]["severity"]) == (28, 34, "DENSE")
    alerts = get("/api/v1/alerts")["alerts"]
    assert sorted(a["vehicle_id"] for a in alerts) == ["BUS-HR06-3303", "CAR-HR05-2202", "TRK-HR38-1101"]
    assert all(a["message_en"].startswith("FOG AHEAD") and "कोहरा" in a["message_hi"] for a in alerts)
    assert all(a["sns_message_id"] for a in alerts) and len(store.OUTBOX) == 3
    cell30 = next(c for c in get("/api/v1/cells", {"direction": "NB"})["cells"] if c["km_index"] == 30)
    assert cell30["classification"] == "CONFIRMED_FOG" and cell30["fog_score"] == pytest.approx(0.963, abs=1e-4)
    s = get("/api/v1/metrics/summary")
    assert s["alerts_total"] == 3 and s["active_fog_km"] == 14


def test_e2e02_expansion_idempotent():
    run("DENSE_FOG_KARNAL")
    cid = next(c["corridor_id"] for c in confirmed() if c["corridor_dir"] == "NH44#NB")
    run("FOG_EXPANSION")
    nb = [c for c in confirmed() if c["corridor_dir"] == "NH44#NB"]
    assert len(nb) == 1 and nb[0]["corridor_id"] == cid and (nb[0]["start_km"], nb[0]["end_km"]) == (26, 35)
    alerts = get("/api/v1/alerts")["alerts"]
    assert len(alerts) == 4 and alerts[0]["vehicle_id"] == "CAR-PB10-6606"


@pytest.mark.parametrize("sid", ["BASTARA_TOLL_NORMAL", "SINGLE_LANE_CRASH", "DEAD_STOP_JAM"])
def test_e2e03_false_positive_immunity(sid):
    run(sid)
    assert confirmed() == [] and get("/api/v1/alerts")["alerts"] == []
    cells = {(c["corridor_dir"], c["km_index"]): c for c in get("/api/v1/cells")["cells"]}
    expect = {"BASTARA_TOLL_NORMAL": (("NH44#NB", 15), "TOLL_NORMAL"),
              "SINGLE_LANE_CRASH": (("NH44#NB", 40), "INCIDENT_ONE_LANE"),
              "DEAD_STOP_JAM": (("NH44#SB", 46), "JAM_STOP_AND_GO")}[sid]
    assert cells[expect[0]]["classification"] == expect[1]
    if sid == "SINGLE_LANE_CRASH":
        assert cells[expect[0]]["fog_score"] == pytest.approx(0.35, abs=1e-4)


def test_e2e04_decay_hysteresis():
    run("DENSE_FOG_KARNAL")
    key = ("NH44#NB", 30)
    before = get_table("cells").get_item(*key)
    clock.advance(100_000)
    decay_sweeper.lambda_handler({}, None)
    c1 = get_table("cells").get_item(*key)
    assert c1["fog_score"] == pytest.approx(0.5778, abs=1e-4) and c1["last_ping_ms"] == before["last_ping_ms"]
    held = [c for c in confirmed() if c["corridor_dir"] == "NH44#NB"]
    assert len(held) == 1 and (held[0]["start_km"], held[0]["end_km"]) == (28, 34)
    clock.advance(60_000)
    decay_sweeper.lambda_handler({}, None)
    assert get_table("cells").get_item(*key)["fog_score"] == pytest.approx(0.3467, abs=1e-4)
    assert confirmed() == []
    assert all(c["status"] == "CLEARED" for c in get("/api/v1/corridors")["corridors"])


def test_e2e05_poison_isolation():
    pings = build_scenario("NORMAL_FLOW", clock.now_ms())[:4]
    recs = [{"eventSource": "aws:sqs", "messageId": f"m{i}", "body": json.dumps(p)} for i, p in enumerate(pings)]
    recs.append({"eventSource": "aws:sqs", "messageId": "poison-1", "body": "{{{"})
    res = fog_aggregator.lambda_handler({"Records": recs}, None)
    assert res == {"batchItemFailures": [{"itemIdentifier": "poison-1"}]}
    assert len(get("/api/v1/vehicles")["vehicles"]) == 4


def test_fog_clearance_scenario_clears():
    run("DENSE_FOG_KARNAL")
    run("FOG_CLEARANCE")
    assert confirmed() == []


def test_bad_requests_have_envelope():
    r = post(scenario_controller.lambda_handler, "/api/v1/scenarios/run", {"scenario_id": "NOPE"})
    assert r["statusCode"] == 400 and json.loads(r["body"])["ok"] is False
    r = telemetry_ingest.lambda_handler({"rawPath": "/api/v1/telemetry/batch", "body": "nope"}, None)
    assert r["statusCode"] == 400 and r["headers"]["Access-Control-Allow-Origin"] == "*"
