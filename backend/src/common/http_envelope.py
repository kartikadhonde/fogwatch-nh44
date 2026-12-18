"""Decimal-safe serialization and uniform CORS JSON envelope (API Gateway payload v2)."""
from __future__ import annotations

import base64
import json
import uuid
from decimal import Decimal

from common.clock import now_ms
from common.config import get_settings


def to_dynamodb(obj):
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, float):
        return Decimal(str(round(obj, 6)))
    if isinstance(obj, int):
        return obj
    if isinstance(obj, dict):
        return {k: to_dynamodb(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_dynamodb(v) for v in obj]
    return obj


def from_dynamodb(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj == obj.to_integral_value() else float(obj)
    if isinstance(obj, dict):
        return {k: from_dynamodb(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [from_dynamodb(v) for v in obj]
    return obj


def _headers() -> dict:
    return {
        "Access-Control-Allow-Origin": get_settings().allowed_origin,
        "Access-Control-Allow-Headers": "Content-Type,X-Request-Id",
        "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        "Content-Type": "application/json",
    }


def _meta(event: dict | None) -> dict:
    rid = None
    if event:
        rid = (event.get("headers") or {}).get("x-request-id") \
            or (event.get("requestContext") or {}).get("requestId")
    return {"timestamp_ms": now_ms(), "request_id": rid or f"req-{uuid.uuid4().hex[:8]}", "version": "1.0"}


def ok_response(data, status: int = 200, event: dict | None = None) -> dict:
    body = {"ok": True, "data": from_dynamodb(data), "meta": _meta(event)}
    return {"statusCode": status, "headers": _headers(), "body": json.dumps(body)}


def error_response(code: str, message: str, status: int = 400, details: dict | None = None,
                   event: dict | None = None) -> dict:
    body = {"ok": False, "error": {"code": code, "message": message, "details": details or {}},
            "meta": _meta(event)}
    return {"statusCode": status, "headers": _headers(), "body": json.dumps(body)}


def parse_json_body(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    body = json.loads(raw)
    if not isinstance(body, dict):
        raise ValueError("JSON body must be an object")
    return body
