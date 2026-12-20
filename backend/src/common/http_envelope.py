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


_DDB_WIRE_TYPES = frozenset({"S", "N", "B", "BOOL", "NULL", "M", "L", "SS", "NS", "BS"})


def _is_ddb_wire_av(val) -> bool:
    return isinstance(val, dict) and len(val) == 1 and next(iter(val)) in _DDB_WIRE_TYPES


def _decode_ddb_av(val):
    tag, inner = next(iter(val.items()))
    if tag == "S":
        return inner
    if tag == "N":
        dec = Decimal(inner)
        return int(dec) if dec == dec.to_integral_value() else float(dec)
    if tag in ("BOOL", "B"):
        return inner
    if tag == "NULL":
        return None
    if tag == "M":
        return {k: _decode_ddb_av(v) for k, v in inner.items()}
    if tag == "L":
        return [_decode_ddb_av(v) for v in inner]
    if tag == "SS":
        return set(inner)
    if tag == "NS":
        return {Decimal(x) for x in inner}
    if tag == "BS":
        return set(inner)
    return inner


def from_dynamodb_stream_image(img: dict | None) -> dict:
    """Decode either a DynamoDB Streams AttributeValue image or a LocalTable dict."""
    if not img:
        return {}
    if all(_is_ddb_wire_av(v) for v in img.values()):
        return {k: _decode_ddb_av(v) for k, v in img.items()}
    return from_dynamodb(img)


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
        headers = {str(k).lower(): v for k, v in (event.get("headers") or {}).items()}
        rid = headers.get("x-request-id") or (event.get("requestContext") or {}).get("requestId")
    return {"timestamp_ms": now_ms(), "request_id": rid or f"req-{uuid.uuid4().hex[:8]}", "version": "1.0"}


def ok_response(data, status: int = 200, event: dict | None = None) -> dict:
    body = {"ok": True, "data": from_dynamodb(data), "meta": _meta(event)}
    return {"statusCode": status, "headers": _headers(), "body": json.dumps(body)}


def error_response(code: str, message: str, status: int = 400, details: dict | None = None,
                   event: dict | None = None) -> dict:
    body = {"ok": False, "error": {"code": code, "message": message, "details": details or {}},
            "meta": _meta(event)}
    return {"statusCode": status, "headers": _headers(), "body": json.dumps(body)}


def _reject_json_constant(val: str):
    raise ValueError(f"invalid JSON constant: {val}")


def parse_json_body(event: dict, strict: bool = True) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    kw = {"parse_constant": _reject_json_constant} if strict else {}
    body = json.loads(raw, **kw)
    if not isinstance(body, dict):
        raise ValueError("JSON body must be an object")
    return body
