"""Lazily created, cached boto3 clients (never at import time, so moto can intercept)."""
from __future__ import annotations

from common.config import get_settings

_CACHE: dict[str, object] = {}


def _get(kind: str, factory):
    if kind not in _CACHE:
        _CACHE[kind] = factory()
    return _CACHE[kind]


def _boto3():
    import boto3  # imported lazily: the LOCAL build runs without boto3 installed
    return boto3


def _cfg():
    """Fail fast: botocore's 60 s defaults exceed the 15-30 s Lambda timeouts."""
    from botocore.config import Config
    return Config(
        connect_timeout=5,
        read_timeout=10,
        max_pool_connections=16,
        retries={"total_max_attempts": 3, "mode": "standard"},
    )


def get_dynamodb_resource():
    return _get("ddb", lambda: _boto3().resource("dynamodb", region_name=get_settings().aws_region, config=_cfg()))


def get_table(name: str):
    return get_dynamodb_resource().Table(name)


def get_sqs_client():
    return _get("sqs", lambda: _boto3().client("sqs", region_name=get_settings().aws_region, config=_cfg()))


def get_kinesis_client():
    return _get("kinesis", lambda: _boto3().client("kinesis", region_name=get_settings().aws_region, config=_cfg()))


def get_sns_client():
    return _get("sns", lambda: _boto3().client("sns", region_name=get_settings().aws_region, config=_cfg()))


def get_cloudwatch_client():
    return _get("cw", lambda: _boto3().client("cloudwatch", region_name=get_settings().aws_region, config=_cfg()))


def get_s3_client():
    return _get("s3", lambda: _boto3().client("s3", region_name=get_settings().aws_region, config=_cfg()))


def reset_clients() -> None:
    _CACHE.clear()
