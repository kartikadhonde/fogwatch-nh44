"""Tier-3: smoke test against the deployed stack.

    API_BASE_URL=$(aws cloudformation describe-stacks --stack-name fogwatch-nh44 --region ap-south-1 \
        --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text) \
      pytest tests/integration/test_aws_live_smoke.py -v
"""
import json
import os
import time
import urllib.request

import pytest

BASE = os.environ.get("API_BASE_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE, reason="set API_BASE_URL to the deployed ApiBaseUrl")


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(f"{BASE}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def poll(path: str, pred, timeout_s: float = 20.0):
    deadline = time.time() + timeout_s
    data = None
    while time.time() < deadline:
        _, body = call("GET", path)
        data = body["data"]
        if pred(data):
            return data
        time.sleep(1.5)
    return data


def test_live_pipeline():
    assert call("POST", "/api/v1/scenarios/reset")[0] == 200
    status, body = call("GET", "/api/v1/health")
    assert status == 200 and body["ok"] is True and body["data"]["region"] == "ap-south-1"

    assert call("POST", "/api/v1/scenarios/run", {"scenario_id": "BASTARA_TOLL_NORMAL"})[0] == 200
    cells = poll("/api/v1/cells", lambda d: any(c["km_index"] == 15 for c in d["cells"]))["cells"]
    assert any(c["km_index"] == 15 and c["classification"] == "TOLL_NORMAL" for c in cells)
    assert [c for c in call("GET", "/api/v1/corridors")[1]["data"]["corridors"]
            if c["status"] == "CONFIRMED_FOG"] == []

    assert call("POST", "/api/v1/scenarios/run", {"scenario_id": "DENSE_FOG_KARNAL"})[0] == 200
    corrs = poll("/api/v1/corridors", lambda d: any(c["status"] == "CONFIRMED_FOG" for c in d["corridors"]))
    assert any(c["status"] == "CONFIRMED_FOG" and c["severity"] == "DENSE" for c in corrs["corridors"])
    alerts = poll("/api/v1/alerts", lambda d: len(d["alerts"]) >= 1)["alerts"]
    assert alerts and all(a["sns_message_id"] and not a["sns_message_id"].startswith("local-") for a in alerts)

    assert call("POST", "/api/v1/scenarios/reset")[0] == 200
