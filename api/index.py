"""Vercel adapter for the testable webhook API boundary."""

import json
import os
import secrets
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

from web_api import (
    MAX_BODY_BYTES,
    enrich_runtime_log,
    handle_api_request,
    internal_error_result,
)


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._dispatch(b"")

    def do_POST(self):
        try:
            content_length = int(self.headers.get("content-length", "0"))
        except ValueError:
            content_length = 0
        raw_body = self.rfile.read(min(max(content_length, 0), MAX_BODY_BYTES + 1))
        if content_length > MAX_BODY_BYTES and len(raw_body) <= MAX_BODY_BYTES:
            raw_body += b" " * (MAX_BODY_BYTES + 1 - len(raw_body))
        self._dispatch(raw_body)

    def do_DELETE(self):
        self._dispatch(b"")

    def do_HEAD(self):
        self._dispatch(b"")

    def do_OPTIONS(self):
        self._dispatch(b"")

    def do_PATCH(self):
        self._dispatch(b"")

    def do_PUT(self):
        self._dispatch(b"")

    def _dispatch(self, raw_body):
        request_id = (
            self.headers.get("x-vercel-id")
            or self.headers.get("x-request-id")
            or "req_" + secrets.token_hex(8)
        )
        try:
            result = handle_api_request(
                method=self.command,
                headers=dict(self.headers.items()),
                raw_body=raw_body,
                query_string=urlsplit(self.path).query,
                environment=None,
                request_id=request_id,
            )
        # The platform adapter is the final exception boundary; return no details.
        except Exception:  # noqa: BLE001
            result = internal_error_result(
                method=self.command,
                request_id=request_id,
            )
        encoded_body = json.dumps(
            result.body,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        runtime_log = enrich_runtime_log(
            result.log,
            os.environ,
            event_type="webhook_request",
        )
        print(
            json.dumps(runtime_log, separators=(",", ":"), sort_keys=True), flush=True
        )
        self.send_response(result.status)
        for name, value in result.headers.items():
            self.send_header(name, value)
        self.send_header("content-length", str(len(encoded_body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(encoded_body)

    def log_message(self, format, *args):
        """Suppress the default client-address log; `_dispatch` emits JSON."""
