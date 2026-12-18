"""Non-fatal metrics. In-memory counters always; in AWS (Lambda or a DynamoDB store) each
metric is also printed as a CloudWatch Embedded Metric Format line, which CloudWatch Logs
turns into a FogWatch/NH44 metric without any cloudwatch:PutMetricData permission."""
from __future__ import annotations

import json
import logging
import os

from common.clock import now_ms
from common.config import get_settings

COUNTERS: dict[str, float] = {}
log = logging.getLogger("fogwatch.metrics")


def emit_metric(name: str, value: float = 1, unit: str = "Count", dimensions: dict | None = None) -> None:
    try:
        COUNTERS[name] = COUNTERS.get(name, 0) + value
        s = get_settings()
        if s.store_backend != "DYNAMODB" and not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
            return
        dims = {k: str(v) for k, v in (dimensions or {"Corridor": "NH44"}).items()}
        print(json.dumps({
            "_aws": {"Timestamp": now_ms(), "CloudWatchMetrics": [{
                "Namespace": s.cloudwatch_namespace,
                "Dimensions": [list(dims)],
                "Metrics": [{"Name": name, "Unit": unit}],
            }]},
            **dims,
            name: value,
        }))
    except Exception:  # observability must never break ingestion or alerting
        log.exception("metric emit failed: %s", name)


def reset_metrics() -> None:
    COUNTERS.clear()
