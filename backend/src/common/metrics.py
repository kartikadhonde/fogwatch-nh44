"""Non-fatal metrics: CloudWatch in AWS modes, in-memory counters always."""
from __future__ import annotations

import logging

from common.config import get_settings

COUNTERS: dict[str, float] = {}
log = logging.getLogger("fogwatch.metrics")


def emit_metric(name: str, value: float = 1, unit: str = "Count", dimensions: dict | None = None) -> None:
    try:
        COUNTERS[name] = COUNTERS.get(name, 0) + value
        s = get_settings()
        if s.ingestion_transport == "LOCAL":
            return
        from common.aws_clients import get_cloudwatch_client
        datum = {"MetricName": name, "Value": float(value), "Unit": unit,
                 "Dimensions": [{"Name": k, "Value": str(v)} for k, v in (dimensions or {}).items()]}
        get_cloudwatch_client().put_metric_data(Namespace=s.cloudwatch_namespace, MetricData=[datum])
    except Exception:  # observability must never break ingestion or alerting
        log.exception("metric emit failed: %s", name)


def reset_metrics() -> None:
    COUNTERS.clear()
