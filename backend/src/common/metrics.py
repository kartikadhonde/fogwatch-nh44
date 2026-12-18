"""Non-fatal metrics. Local mode keeps in-memory counters (CloudWatch later)."""
from __future__ import annotations

import logging

COUNTERS: dict[str, float] = {}
log = logging.getLogger("fogwatch.metrics")


def emit_metric(name: str, value: float = 1, unit: str = "Count", dimensions: dict | None = None) -> None:
    try:
        COUNTERS[name] = COUNTERS.get(name, 0) + value
    except Exception:  # observability must never break the pipeline
        log.exception("metric emit failed")


def reset_metrics() -> None:
    COUNTERS.clear()
