"""Serve built SPA static assets from the private FrontendBucket over API Gateway HTTP API."""
from __future__ import annotations

import base64
import mimetypes
import os

from botocore.exceptions import ClientError

from common.config import aws_client, get_settings

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
}
TEXT_PREFIXES = ("text/", "application/javascript", "application/json", "image/svg+xml")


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
        if code in ("NoSuchKey", "AccessDenied", "404", "403"):
            return None
        raise


def lambda_handler(event, context):
    bucket = os.environ.get("FRONTEND_BUCKET", "")
    if not bucket:
        return {"statusCode": 503, "headers": {"Content-Type": "text/plain"}, "body": "Frontend bucket not configured"}

    raw_path = (event.get("rawPath") or "/").lstrip("/")
    if ".." in raw_path.split("/"):
        return {"statusCode": 400, "headers": {"Content-Type": "text/plain"}, "body": "Invalid path"}

    key = raw_path or "index.html"
    s3 = aws_client("s3", get_settings().aws_region)
    data = _fetch_object(s3, bucket, key)
    if data is None and not key.startswith("assets/") and "." not in os.path.basename(key):
        key = "index.html"
        data = _fetch_object(s3, bucket, key)
    if data is None:
        return {"statusCode": 404, "headers": {"Content-Type": "text/plain"}, "body": "Not found"}

    ctype = _content_type(key)
    cache_ctrl = "no-cache, no-store, must-revalidate" if key == "index.html" else "public, max-age=31536000, immutable"
    is_text = ctype.startswith(TEXT_PREFIXES)
    return {
        "statusCode": 200,
        "headers": {"Content-Type": ctype, "Cache-Control": cache_ctrl},
        "body": data.decode("utf-8") if is_text else base64.b64encode(data).decode("ascii"),
        "isBase64Encoded": not is_text,
    }
