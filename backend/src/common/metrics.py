"""Non-fatal metrics. Local mode keeps counters; AWS Lambda mode also emits CloudWatch EMF."""
from __future__ import annotations

import json
import logging
import os
import threading

from common.clock import now_ms
from common.config import get_settings

COUNTERS: dict[str, float] = {}
_LOCK = threading.Lock()
log = logging.getLogger("fogwatch.metrics")


def emit_metric(name: str, value: float = 1, unit: str = "Count", dimensions: dict | None = None) -> None:
    try:
        with _LOCK:
            COUNTERS[name] = COUNTERS.get(name, 0) + value
        s = get_settings()
        in_aws = s.store_backend == "DYNAMODB" or s.ingestion_transport != "LOCAL"
        if in_aws or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
            dims = dimensions or {"Corridor": "NH44"}
            emf = {
                "_aws": {
                    "Timestamp": now_ms(),
                    "CloudWatchMetrics": [{
                        "Namespace": s.cloudwatch_namespace,
                        "Dimensions": [list(dims.keys())],
                        "Metrics": [{"Name": name, "Unit": unit}],
                    }],
                },
                **dims,
                name: value,
            }
            print(json.dumps(emf))
    except Exception:  # observability must never break ingestion or alerting
        log.exception("metric emit failed: %s", name)


def reset_metrics() -> None:
    with _LOCK:
        COUNTERS.clear()
