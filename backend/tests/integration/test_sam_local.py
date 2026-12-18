"""Tier-2: invoke handlers inside the Lambda container via `sam local invoke`.

Skipped unless Docker is running and `sam build` has been run. Handlers that need tables
(aggregator, alert engine, scenario, sweeper) are expected to reach AWS and fail on missing
resources; here we only assert they import and run in the python3.12 container.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]


def _docker_up() -> bool:
    if not shutil.which("docker") or not shutil.which("sam"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


pytestmark = pytest.mark.skipif(
    not _docker_up() or not (BACKEND / ".aws-sam" / "build").exists(),
    reason="needs Docker running, sam on PATH and a prior `sam build`")


def invoke(fn: str, event: str) -> dict:
    out = subprocess.run(["sam", "local", "invoke", fn, "-e", f"events/{event}", "--skip-pull-image"],
                         cwd=BACKEND, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_health_in_container():
    res = invoke("ReadApiFunction", "http_health.json")
    body = json.loads(res["body"])
    assert res["statusCode"] == 200 and body["ok"] is True
    assert body["data"]["transport"] == "SQS"
    assert res["headers"]["Access-Control-Allow-Origin"]
