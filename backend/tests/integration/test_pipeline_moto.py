"""Tier-1: full multi-Lambda choreography on moto v5, in SQS and KINESIS modes."""
import json

import pytest

from common import clock
from common.store import get_table
from core.simulator import build_scenario
from handlers import decay_sweeper, fog_aggregator, read_api, scenario_controller, telemetry_ingest


def api_get(path, q=None):
    r = read_api.lambda_handler({"rawPath": path, "queryStringParameters": q}, None)
    assert r["statusCode"] == 200, r["body"]
    return json.loads(r["body"])["data"]


def run(stack, sid):
    r = scenario_controller.lambda_handler(
        {"rawPath": "/api/v1/scenarios/run", "body": json.dumps({"scenario_id": sid})}, None)
    assert r["statusCode"] == 200, r["body"]
    stack.pump()


def confirmed(direction="NB"):
    return [c for c in api_get("/api/v1/corridors", {"direction": direction})["corridors"]
            if c["status"] == "CONFIRMED_FOG"]



def test_e2e01_dense_fog(aws_stack):
    run(aws_stack, "DENSE_FOG_KARNAL")
    [c] = confirmed()
    assert (c["start_km"], c["end_km"], c["severity"]) == (28, 34, "DENSE")
    alerts = api_get("/api/v1/alerts")["alerts"]
    assert sorted(a["vehicle_id"] for a in alerts) == ["BUS-HR06-3303", "CAR-HR05-2202", "TRK-HR38-1101"]
    assert all(a["sns_message_id"] and not a["sns_message_id"].startswith("local-") for a in alerts)
    assert all("कोहरा" in a["message_hi"] for a in alerts)
    cell = get_table("cells").get_item("NH44#NB", 30)
    assert cell["classification"] == "CONFIRMED_FOG" and cell["fog_score"] == pytest.approx(0.963, abs=1e-4)
    assert all(r == {"batchItemFailures": []} for r in aws_stack.aggregator_results + aws_stack.alert_results)


def test_e2e02_expansion_idempotent(aws_stack):
    run(aws_stack, "DENSE_FOG_KARNAL")
    [c] = confirmed()
    run(aws_stack, "FOG_EXPANSION")
    [c2] = confirmed()
    assert c2["corridor_id"] == c["corridor_id"] and (c2["start_km"], c2["end_km"]) == (26, 35)
    alerts = api_get("/api/v1/alerts")["alerts"]
    assert len(alerts) == 4 and alerts[0]["vehicle_id"] == "CAR-PB10-6606"
    dedup = get_table("vehicles").query(f"DEDUP#{c['corridor_id']}")
    assert len(dedup) == 4


@pytest.mark.parametrize("sid", ["BASTARA_TOLL_NORMAL", "SINGLE_LANE_CRASH", "DEAD_STOP_JAM"])
def test_e2e03_false_positive_immunity(aws_stack, sid):
    run(aws_stack, sid)
    assert confirmed("NB") == [] and confirmed("SB") == []
    assert api_get("/api/v1/alerts")["alerts"] == []


def test_e2e04_decay_hysteresis(aws_stack):
    run(aws_stack, "DENSE_FOG_KARNAL")
    last = get_table("cells").get_item("NH44#NB", 30)["last_ping_ms"]
    clock.advance(100_000)
    decay_sweeper.lambda_handler({}, None)
    c1 = get_table("cells").get_item("NH44#NB", 30)
    assert c1["fog_score"] == pytest.approx(0.5778, abs=1e-4) and c1["last_ping_ms"] == last
    assert len(confirmed()) == 1
    clock.advance(60_000)
    decay_sweeper.lambda_handler({}, None)
    assert get_table("cells").get_item("NH44#NB", 30)["fog_score"] == pytest.approx(0.3467, abs=1e-4)
    assert confirmed() == []


def test_e2e05_poison_isolation(aws_stack):
    pings = build_scenario("NORMAL_FLOW", clock.now_ms())[:4]
    recs = [{"eventSource": "aws:sqs", "messageId": f"m{i}", "body": json.dumps(p)} for i, p in enumerate(pings)]
    recs.append({"eventSource": "aws:sqs", "messageId": "poison-1", "body": "{{{"})
    assert fog_aggregator.lambda_handler({"Records": recs}, None) == {
        "batchItemFailures": [{"itemIdentifier": "poison-1"}]}
    assert len(api_get("/api/v1/vehicles")["vehicles"]) == 4


def test_ingest_api_and_reset(aws_stack):
    pings = build_scenario("DENSE_FOG_KARNAL", clock.now_ms())
    r = telemetry_ingest.lambda_handler({"rawPath": "/api/v1/telemetry/batch",
                                         "body": json.dumps({"pings": pings})}, None)
    assert r["statusCode"] == 202 and json.loads(r["body"])["data"]["accepted"] == len(pings)
    aws_stack.pump()
    assert len(confirmed()) == 1
    r = scenario_controller.lambda_handler({"rawPath": "/api/v1/scenarios/reset"}, None)
    deleted = json.loads(r["body"])["data"]["deleted"]
    assert deleted["alerts"] == 3 and deleted["dedup"] == 3
    assert api_get("/api/v1/cells")["cells"] == [] and api_get("/api/v1/vehicles")["vehicles"] == []
    assert api_get("/api/v1/corridors")["corridors"] == [] and api_get("/api/v1/alerts")["alerts"] == []
