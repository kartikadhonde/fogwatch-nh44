"""Serve built SPA static assets from the private FrontendBucket over API Gateway HTTP API."""
from __future__ import annotations

import base64
import logging
import mimetypes
import os
import posixpath
from urllib.parse import unquote

from botocore.exceptions import ClientError

from common.aws_clients import get_s3_client
from common.http_envelope import error_response

log = logging.getLogger("fogwatch.frontend_proxy")

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".woff2": "font/woff2",
}
TEXT_PREFIXES = ("text/", "application/javascript", "application/json", "image/svg+xml")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def _content_type(key: str) -> str:
    ext = os.path.splitext(key)[1].lower()
    if ext in MIME_OVERRIDES:
        return MIME_OVERRIDES[ext]
    guessed, _ = mimetypes.guess_type(key)
    return guessed or "application/octet-stream"


def _fetch_object(s3, bucket: str, key: str) -> bytes | None:
    try:
        resp = s3.get_object(Bucket=bucket, Key=key)
        with resp["Body"] as body:
            return body.read()
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in ("NoSuchKey", "404"):
            return None
        if code in ("AccessDenied", "403"):
            log.warning("S3 access denied for s3://%s/%s (missing object or IAM issue)", bucket, key)
            return None
        raise


def _sanitize_key(raw_path: str) -> str | None:
    decoded = unquote(raw_path or "/")
    if "\x00" in decoded or "\\" in decoded:
        return None
    parts = [p for p in decoded.split("/") if p and p != "."]
    if ".." in parts:
        return None
    normalized = posixpath.join(*parts) if parts else ""
    return normalized


def lambda_handler(event, context):
    bucket = os.environ.get("FRONTEND_BUCKET", "")
    if not bucket:
        return {
            "statusCode": 503,
            "headers": {"Content-Type": "text/plain", **SECURITY_HEADERS},
            "body": "Frontend bucket not configured",
        }

    sanitized = _sanitize_key(event.get("rawPath") or "/")
    if sanitized is None:
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "text/plain", **SECURITY_HEADERS},
            "body": "Invalid path",
        }

    if sanitized == "api" or sanitized.startswith("api/"):
        return error_response("NOT_FOUND", f"no route /{sanitized}", 404, event=event)

    key = sanitized or "index.html"
    s3 = get_s3_client()
    data = _fetch_object(s3, bucket, key)
    if data is None and not key.startswith("assets/") and "." not in os.path.basename(key):
        key = "index.html"
        data = _fetch_object(s3, bucket, key)
    if data is None:
        return {
            "statusCode": 404,
            "headers": {"Content-Type": "text/plain", **SECURITY_HEADERS},
            "body": "Not found",
        }

    ctype = _content_type(key)
    cache_ctrl = "no-cache, no-store, must-revalidate" if key == "index.html" else "public, max-age=31536000, immutable"
    is_text = ctype.startswith(TEXT_PREFIXES)
    return {
        "statusCode": 200,
        "headers": {"Content-Type": ctype, "Cache-Control": cache_ctrl, **SECURITY_HEADERS},
        "body": data.decode("utf-8") if is_text else base64.b64encode(data).decode("ascii"),
        "isBase64Encoded": not is_text,
    }
