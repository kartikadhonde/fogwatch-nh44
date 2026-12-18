import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from common import clock, metrics, store
from common.aws_clients import reset_clients


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.setenv("INGESTION_TRANSPORT", "LOCAL")
    monkeypatch.delenv("STORE_BACKEND", raising=False)
    monkeypatch.setenv("ALLOWED_ORIGIN", "*")
    reset_clients()
    store.reset_store()
    metrics.reset_metrics()
    clock.reset()
    yield
    clock.reset()


@pytest.fixture(params=["SQS", "KINESIS"])
def aws_stack(request, monkeypatch):
    from moto import mock_aws

    from aws_harness import AwsStack
    with mock_aws():
        yield AwsStack(monkeypatch, request.param)
    reset_clients()
