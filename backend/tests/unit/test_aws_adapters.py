"""Unit tests for AWS adapters (DynamoDB, SQS, SNS, DynamoDB Streams wire format, EMF)."""
from __future__ import annotations

import json

import pytest

from common import aws_clients, config, metrics, stream_adapter
from common.http_envelope import from_dynamodb_stream_image
from handlers import alert_engine, frontend_proxy, read_api


def test_stream_image_wire_and_local():
    wire = {
        "corridor_dir": {"S": "NH44#NB"},
        "corridor_id": {"S": "FOG-NB-28-1766187000"},
        "start_km": {"N": "28"},
        "end_km": {"N": "34"},
        "confidence": {"N": "0.963"},
        "status": {"S": "CONFIRMED_FOG"},
        "severity": {"S": "DENSE"},
        "meta": {"M": {"nested": {"BOOL": True}, "items": {"L": [{"N": "1"}, {"S": "x"}]}}},
    }
    decoded = from_dynamodb_stream_image(wire)
    assert decoded["start_km"] == 28 and isinstance(decoded["start_km"], int)
    assert decoded["confidence"] == pytest.approx(0.963)
    assert decoded["meta"] == {"nested": True, "items": [1, "x"]}

    rec = {"eventName": "INSERT", "dynamodb": {"NewImage": wire}}
    assert stream_adapter.corridor_stream_filter(rec)
    assert not stream_adapter.corridor_stream_filter(
        {"eventName": "MODIFY", "dynamodb": {"NewImage": {**wire, "status": {"S": "CLEARED"}}}}
    )


def test_sqs_publish_batches_and_requires_url(monkeypatch):
    monkeypatch.setenv("INGESTION_TRANSPORT", "SQS")
    monkeypatch.setenv("TELEMETRY_QUEUE_URL", "")
    with pytest.raises(ValueError, match="TELEMETRY_QUEUE_URL"):
        stream_adapter.publish_pings([{"vehicle_id": "V1"}])

    sent_batches = []

    class FakeSQS:
        def send_message_batch(self, QueueUrl, Entries):
            sent_batches.append((QueueUrl, Entries))
            return {"Successful": [{"Id": e["Id"]} for e in Entries], "Failed": []}

    monkeypatch.setenv("TELEMETRY_QUEUE_URL", "https://sqs.ap-south-1.amazonaws.com/123/q.fifo")
    monkeypatch.setattr(aws_clients, "get_sqs_client", lambda: FakeSQS())

    res = stream_adapter.publish_pings([{"vehicle_id": f"V{i}"} for i in range(260)])
    assert res["published"] == 260 and res["failed"] == 0
    per_msg = stream_adapter.PINGS_PER_MESSAGE
    assert len(sent_batches) == 1 and len(sent_batches[0][1]) == -(-260 // per_msg)
    assert sent_batches[0][1][0]["MessageGroupId"] == "NH44"
    assert sent_batches[0][1][0]["MessageDeduplicationId"]

    good, bad = stream_adapter.extract_pings({
        "Records": [{"eventSource": "aws:sqs", "messageId": "m1", "body": sent_batches[0][1][0]["MessageBody"]}]
    })
    assert len(good) == per_msg and bad == []


def test_sns_publish_emf_and_health(monkeypatch, capsys):
    monkeypatch.setenv("INGESTION_TRANSPORT", "SQS")
    monkeypatch.setenv("STORE_BACKEND", "DYNAMODB")
    monkeypatch.setenv("FOG_ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:fog-alerts")

    published = []

    class FakeSNS:
        def publish(self, **kwargs):
            published.append(kwargs)
            return {"MessageId": "sns-msg-1"}

    monkeypatch.setattr(alert_engine, "get_sns_client", lambda: FakeSNS())
    mid = alert_engine.publish({
        "corridor_id": "FOG-NB-28-1766187000",
        "vehicle_id": "TRK-HR38-1101",
        "corridor_dir": "NH44#NB",
        "severity": "DENSE",
        "message_en": "FOG AHEAD",
        "message_hi": "आगे कोहरा",
    })
    assert mid == "sns-msg-1" and len(published) == 1

    metrics.emit_metric("AlertsDispatched", 2)
    out = capsys.readouterr().out.strip().splitlines()[-1]
    emf = json.loads(out)
    assert emf["_aws"]["CloudWatchMetrics"][0]["Namespace"] == config.get_settings().cloudwatch_namespace
    assert emf["AlertsDispatched"] == 2

    health = read_api.get_health({})
    assert health["store"] == "dynamodb" and health["transport"] == "SQS"


def test_frontend_proxy_serves_spa_and_assets(monkeypatch):
    from botocore.exceptions import ClientError

    objects = {
        "index.html": b"<!doctype html><html></html>",
        "assets/app.js": b"console.log(1)",
        "logo.png": b"\x89PNG\r\n",
    }

    class FakeBody:
        def __init__(self, data: bytes):
            self._data = data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self._data

    class FakeS3:
        def get_object(self, Bucket, Key):
            if Key not in objects:
                raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "missing"}}, "GetObject")
            return {"Body": FakeBody(objects[Key])}

    monkeypatch.setenv("FRONTEND_BUCKET", "bkt")
    monkeypatch.setattr(frontend_proxy, "aws_client", lambda *a, **kw: FakeS3())

    r_root = frontend_proxy.lambda_handler({"rawPath": "/"}, None)
    assert r_root["statusCode"] == 200 and "text/html" in r_root["headers"]["Content-Type"]
    assert r_root["isBase64Encoded"] is False

    r_spa = frontend_proxy.lambda_handler({"rawPath": "/corridors/28"}, None)
    assert r_spa["statusCode"] == 200 and r_spa["body"] == "<!doctype html><html></html>"

    r_bin = frontend_proxy.lambda_handler({"rawPath": "/logo.png"}, None)
    assert r_bin["statusCode"] == 200 and r_bin["isBase64Encoded"] is True

    r_miss = frontend_proxy.lambda_handler({"rawPath": "/assets/nope.js"}, None)
    assert r_miss["statusCode"] == 404
