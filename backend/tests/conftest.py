import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from common import clock, metrics, store


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.setenv("INGESTION_TRANSPORT", "LOCAL")
    monkeypatch.setenv("STORE_BACKEND", "LOCAL")
    monkeypatch.setenv("ALLOWED_ORIGIN", "*")
    store.reset_store()
    metrics.reset_metrics()
    clock.reset()
    yield
    clock.reset()
