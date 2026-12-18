"""Environment-driven settings, read fresh on every call (never cached at import)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


@lru_cache(maxsize=8)
def aws_client(service: str, region: str, max_pool: int = 10):
    import boto3
    from botocore.config import Config

    cfg = Config(
        retries={"total_max_attempts": 3, "mode": "standard"},
        connect_timeout=5,
        read_timeout=10,
        max_pool_connections=max_pool,
    )
    return boto3.client(service, region_name=region, config=cfg)


@lru_cache(maxsize=4)
def aws_resource(service: str, region: str):
    import boto3
    from botocore.config import Config

    cfg = Config(retries={"total_max_attempts": 3, "mode": "standard"}, connect_timeout=5, read_timeout=10)
    return boto3.resource(service, region_name=region, config=cfg)


@dataclass(frozen=True)
class Settings:
    aws_region: str
    ingestion_transport: str
    store_backend: str
    telemetry_queue_url: str
    telemetry_stream_name: str
    cell_state_table: str
    fog_corridors_table: str
    vehicle_state_table: str
    vehicle_gsi1_name: str
    fog_alerts_topic_arn: str
    cloudwatch_namespace: str
    allowed_origin: str


def get_settings() -> Settings:
    e = os.environ.get
    transport = e("INGESTION_TRANSPORT", "LOCAL").upper()
    default_store = "LOCAL" if transport == "LOCAL" else "DYNAMODB"
    return Settings(
        aws_region=e("AWS_REGION", "ap-south-1"),
        ingestion_transport=transport,
        store_backend=e("STORE_BACKEND", default_store).upper(),
        telemetry_queue_url=e("TELEMETRY_QUEUE_URL", ""),
        telemetry_stream_name=e("TELEMETRY_STREAM_NAME", ""),
        cell_state_table=e("CELL_STATE_TABLE", "fogwatch-cell-state"),
        fog_corridors_table=e("FOG_CORRIDORS_TABLE", "fogwatch-corridors"),
        vehicle_state_table=e("VEHICLE_STATE_TABLE", "fogwatch-vehicle-state"),
        vehicle_gsi1_name=e("VEHICLE_GSI1_NAME", "GSI1"),
        fog_alerts_topic_arn=e("FOG_ALERTS_TOPIC_ARN", ""),
        cloudwatch_namespace=e("CLOUDWATCH_NAMESPACE", "FogWatch/NH44"),
        allowed_origin=e("ALLOWED_ORIGIN", "*"),
    )
