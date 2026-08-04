"""Vercel cron adapter for a side-effect-free runtime heartbeat."""

import json
import os
import secrets
from http.server import BaseHTTPRequestHandler

from web_api import (
    enrich_runtime_log,
    handle_monitor_request,
    internal_error_result,
)


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._dispatch()

    def do_DELETE(self):
        self._dispatch()

    def do_HEAD(self):
        self._dispatch()

    def do_OPTIONS(self):
        self._dispatch()

    def do_PATCH(self):
        self._dispatch()

    def do_POST(self):
        self._dispatch()

    def do_PUT(self):
        self._dispatch()

    def _dispatch(self):
        request_id = (
            self.headers.get("x-vercel-id")
            or self.headers.get("x-request-id")
            or "cron_" + secrets.token_hex(8)
        )
        try:
            result = handle_monitor_request(
                method=self.command,
                headers=dict(self.headers.items()),
                environment=os.environ,
                request_id=request_id,
            )
        except Exception:  # noqa: BLE001
            result = internal_error_result(
                method=self.command,
                request_id=request_id,
            )

        runtime_log = enrich_runtime_log(
            result.log,
            os.environ,
            event_type="runtime_heartbeat",
        )
        encoded_body = json.dumps(
            result.body,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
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
