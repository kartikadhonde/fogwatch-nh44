"""Local HTTP server exposing the API Gateway routes over the Lambda handlers (no AWS).

Run:  python backend/src/local_server.py   (serves http://127.0.0.1:3000)
"""
from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common.http_envelope import error_response
from common.store import LOCK
from handlers import decay_sweeper, read_api, scenario_controller, telemetry_ingest

POST_ROUTES = {
    "/api/v1/telemetry/batch": telemetry_ingest.lambda_handler,
    "/api/v1/scenarios/run": scenario_controller.lambda_handler,
    "/api/v1/scenarios/reset": scenario_controller.lambda_handler,
}


MAX_BODY_BYTES = 2_000_000


class Handler(BaseHTTPRequestHandler):
    def _event(self, method: str) -> tuple[dict | None, dict | None]:
        u = urlsplit(self.path)
        raw_len = self.headers.get("Content-Length")
        try:
            n = int(raw_len) if raw_len else 0
        except ValueError:
            return None, error_response("INVALID_LENGTH", "Content-Length must be an integer", 400)
        if n < 0 or n > MAX_BODY_BYTES:
            return None, error_response("PAYLOAD_TOO_LARGE", f"Body must be 0..{MAX_BODY_BYTES} bytes", 413)
        body = None
        if n:
            try:
                body = self.rfile.read(n).decode("utf-8")
            except UnicodeDecodeError:
                return None, error_response("INVALID_ENCODING", "Request body must be valid UTF-8", 400)
        return {"version": "2.0", "rawPath": u.path, "routeKey": f"{method} {u.path}",
                "queryStringParameters": dict(parse_qsl(u.query)) or None,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "requestContext": {"requestId": f"req-{uuid.uuid4().hex[:8]}", "http": {"method": method}},
                "body": body, "isBase64Encoded": False}, None

    def _send(self, resp: dict) -> None:
        body = resp["body"].encode()
        self.send_response(resp["statusCode"])
        for k, v in resp["headers"].items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):  # CORS preflight (API Gateway does this in AWS)
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", os.environ.get("ALLOWED_ORIGIN", "*"))
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type,X-Request-Id")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def do_GET(self):
        ev, err = self._event("GET")
        if err:
            return self._send(err)
        with LOCK:
            self._send(read_api.lambda_handler(ev, None))

    def do_POST(self):
        ev, err = self._event("POST")
        if err:
            return self._send(err)
        fn = POST_ROUTES.get((ev["rawPath"] or "").rstrip("/") or "/")
        if not fn:
            return self._send(error_response("NOT_FOUND", f"no route {ev['rawPath']}", 404, event=ev))
        with LOCK:
            self._send(fn(ev, None))

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[api] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}\n")


def _sweeper_loop(interval: float) -> None:
    while True:
        time.sleep(interval)
        with LOCK:
            try:
                decay_sweeper.lambda_handler({"source": "local.schedule"}, None)
            except Exception as exc:  # keep the loop alive
                sys.stderr.write(f"[decay] error: {exc}\n")


def main() -> None:
    port = int(os.environ.get("PORT", "3000"))
    interval = float(os.environ.get("DECAY_INTERVAL_S", "60"))
    threading.Thread(target=_sweeper_loop, args=(interval,), daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"FogWatch NH-44 local API on http://127.0.0.1:{port} (decay sweep every {interval:.0f}s)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
