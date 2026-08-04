import hashlib
import hmac
import json
import unittest
from pathlib import Path

from web_api import (
    enrich_runtime_log,
    handle_api_request,
    handle_monitor_request,
    internal_error_result,
)

SIGNING_SECRET = "web-api-test-secret"


def valid_event(event_id="evt_web_001"):
    return {
        "event_id": event_id,
        "event_type": "contact.upserted",
        "occurred_at": "2026-08-04T20:00:00+07:00",
        "contact": {
            "email": "buyer@example.com",
            "full_name": "Ada Lovelace",
            "company": "Analytical Engines",
        },
    }


def signed_headers(raw_body, secret=SIGNING_SECRET):
    digest = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return {
        "content-type": "application/json; charset=utf-8",
        "x-webhook-signature": "sha256=" + digest,
    }


class WebApiContractTests(unittest.TestCase):
    def request(
        self,
        method="POST",
        payload=None,
        *,
        headers=None,
        query_string="",
        environment=None,
        raw_body=None,
    ):
        if raw_body is None:
            payload = valid_event() if payload is None else payload
            raw_body = json.dumps(payload, separators=(",", ":")).encode()
        effective_headers = signed_headers(raw_body) if headers is None else headers
        effective_environment = (
            {"WEBHOOK_SIGNING_SECRET": SIGNING_SECRET}
            if environment is None
            else environment
        )
        return handle_api_request(
            method=method,
            headers=effective_headers,
            raw_body=raw_body,
            query_string=query_string,
            environment=effective_environment,
            request_id="req_test_001",
        )

    def test_health_is_public_and_discloses_no_secret(self):
        result = self.request(
            method="GET",
            headers={},
            environment={},
            raw_body=b"",
        )

        self.assertEqual(result.status, 200)
        self.assertEqual(
            result.body,
            {
                "mode": "dry-run",
                "request_id": "req_test_001",
                "service": "webhook-reliability-boundary",
                "status": "ok",
                "version": "1.0",
            },
        )
        self.assertNotIn(SIGNING_SECRET, json.dumps(result.body))
        self.assertEqual(result.headers["cache-control"], "no-store")

    def test_unsupported_method_returns_allow_header(self):
        result = self.request(method="DELETE")

        self.assertEqual(result.status, 405)
        self.assertEqual(result.headers["allow"], "GET, POST")
        self.assertEqual(result.body["error"]["code"], "method_not_allowed")

    def test_internal_error_response_exposes_no_exception_detail(self):
        result = internal_error_result(
            method="POST",
            request_id="unsafe request id",
        )

        self.assertEqual(result.status, 500)
        self.assertEqual(result.body["error"]["code"], "internal_error")
        self.assertEqual(result.body["request_id"], "request-id-unavailable")
        self.assertNotIn("exception", json.dumps(result.body).lower())

    def test_missing_runtime_secret_fails_closed_before_processing(self):
        result = self.request(environment={})

        self.assertEqual(result.status, 503)
        self.assertEqual(result.body["error"]["code"], "service_unavailable")
        self.assertNotIn("runs", result.body)

    def test_non_json_content_type_is_rejected(self):
        raw_body = json.dumps(valid_event()).encode()
        result = self.request(
            raw_body=raw_body,
            headers={
                **signed_headers(raw_body),
                "content-type": "text/plain",
            },
        )

        self.assertEqual(result.status, 415)
        self.assertEqual(result.body["error"]["code"], "unsupported_media_type")

    def test_invalid_signature_is_rejected_without_processing(self):
        raw_body = json.dumps(valid_event()).encode()
        result = self.request(
            raw_body=raw_body,
            headers={
                "content-type": "application/json",
                "x-webhook-signature": "sha256=" + ("0" * 64),
            },
        )

        self.assertEqual(result.status, 401)
        self.assertEqual(result.body["error"]["code"], "invalid_signature")
        self.assertNotIn("runs", result.body)

    def test_oversized_body_is_rejected_before_json_parsing(self):
        raw_body = b"{" + (b" " * 65_536) + b"}"
        result = self.request(raw_body=raw_body, headers=signed_headers(raw_body))

        self.assertEqual(result.status, 413)
        self.assertEqual(result.body["error"]["code"], "payload_too_large")

    def test_invalid_json_returns_bounded_error(self):
        raw_body = b"{not-json"
        result = self.request(raw_body=raw_body, headers=signed_headers(raw_body))

        self.assertEqual(result.status, 400)
        self.assertEqual(result.body["error"]["code"], "invalid_json")
        self.assertNotIn("not-json", json.dumps(result.body))

    def test_invalid_query_parameters_are_rejected(self):
        scenario_result = self.request(query_string="scenario=unknown")
        attempts_result = self.request(query_string="max_attempts=0")

        self.assertEqual(scenario_result.status, 400)
        self.assertEqual(
            scenario_result.body["error"]["code"], "invalid_query_parameter"
        )
        self.assertEqual(attempts_result.status, 400)
        self.assertEqual(
            attempts_result.body["error"]["code"], "invalid_query_parameter"
        )

    def test_valid_signed_event_returns_safe_dry_run_evidence(self):
        result = self.request()

        self.assertEqual(result.status, 200)
        self.assertEqual(result.body["mode"], "dry-run")
        self.assertEqual(result.body["request_id"], "req_test_001")
        self.assertEqual(result.body["runs"][0]["outcome"], "would_write")
        self.assertEqual(
            result.body["authentication"],
            {
                "algorithm": "hmac-sha256",
                "signature": "[REDACTED]",
                "verified": True,
            },
        )
        self.assertEqual(
            result.body["ledger"],
            {"backend": "sqlite", "durability_scope": "single_request"},
        )
        self.assertEqual(
            result.body["safety"],
            {
                "network_calls": 0,
                "retry_delays_executed": 0,
                "secrets_rendered": False,
            },
        )
        self.assertEqual(result.log["outcome"], "would_write")
        self.assertEqual(result.log["status"], 200)
        self.assertNotIn(SIGNING_SECRET, json.dumps(result.log))
        self.assertNotIn("buyer@example.com", json.dumps(result.log))

    def test_duplicate_in_one_delivery_is_suppressed(self):
        event = valid_event()
        result = self.request(payload=[event, event])

        self.assertEqual(result.status, 200)
        self.assertEqual(
            [run["outcome"] for run in result.body["runs"]],
            ["would_write", "duplicate_suppressed"],
        )
        self.assertEqual(result.log["event_count"], 2)

    def test_event_batch_is_bounded(self):
        result = self.request(payload=[valid_event(str(index)) for index in range(11)])

        self.assertEqual(result.status, 413)
        self.assertEqual(result.body["error"]["code"], "event_batch_too_large")

    def test_invalid_event_returns_validation_issues_without_processing(self):
        result = self.request(payload={})

        self.assertEqual(result.status, 422)
        self.assertEqual(result.body["error"]["code"], "invalid_webhook")
        self.assertGreater(len(result.body["error"]["issues"]), 0)
        self.assertNotIn("runs", result.body)

    def test_retry_exhaustion_is_visible_as_conflict_state(self):
        result = self.request(query_string="scenario=transient-always&max_attempts=2")

        self.assertEqual(result.status, 409)
        self.assertEqual(result.body["runs"][0]["outcome"], "retry_exhausted")
        self.assertEqual(result.log["outcome"], "retry_exhausted")


class RuntimeMonitorContractTests(unittest.TestCase):
    def request(
        self, *, method="GET", headers=None, environment=None, request_id="cron_1"
    ):
        return handle_monitor_request(
            method=method,
            headers={} if headers is None else headers,
            environment={} if environment is None else environment,
            request_id=request_id,
        )

    def test_monitor_fails_closed_without_cron_secret(self):
        result = self.request()

        self.assertEqual(result.status, 503)
        self.assertEqual(result.body["error"]["code"], "service_unavailable")

    def test_monitor_rejects_invalid_authorization(self):
        result = self.request(
            headers={"authorization": "Bearer incorrect"},
            environment={"CRON_SECRET": "monitor-test-secret"},
        )

        self.assertEqual(result.status, 401)
        self.assertEqual(result.body["error"]["code"], "invalid_monitor_authorization")

    def test_monitor_rejects_non_ascii_authorization_as_bounded_401(self):
        result = self.request(
            headers={"authorization": "Bearer é"},
            environment={"CRON_SECRET": "monitor-test-secret"},
        )

        self.assertEqual(result.status, 401)
        self.assertEqual(result.body["error"]["code"], "invalid_monitor_authorization")

    def test_monitor_rejects_non_get_method(self):
        result = self.request(
            method="POST",
            headers={"authorization": "Bearer monitor-test-secret"},
            environment={"CRON_SECRET": "monitor-test-secret"},
        )

        self.assertEqual(result.status, 405)
        self.assertEqual(result.headers["allow"], "GET")
        self.assertEqual(result.body["error"]["code"], "method_not_allowed")

    def test_monitor_returns_side_effect_free_commit_bound_evidence(self):
        commit = "a" * 40
        deployment_id = "dpl_7Gw5ZMBpQA8h9GF832KGp7nwbuh3"
        environment = {
            "CRON_SECRET": "monitor-test-secret",
            "VERCEL_DEPLOYMENT_ID": deployment_id,
            "VERCEL_ENV": "production",
            "VERCEL_GIT_COMMIT_SHA": commit,
            "VERCEL_REGION": "iad1",
        }
        result = self.request(
            headers={"authorization": "Bearer monitor-test-secret"},
            environment=environment,
        )
        runtime_log = enrich_runtime_log(
            result.log,
            environment,
            event_type="runtime_heartbeat",
        )

        self.assertEqual(result.status, 200)
        self.assertEqual(result.body["check"], "runtime-heartbeat")
        self.assertEqual(result.body["deployment_commit"], commit)
        self.assertEqual(result.body["deployment_id"], deployment_id)
        self.assertEqual(result.body["runtime_environment"], "production")
        self.assertEqual(
            result.body["side_effects"],
            {"outbound_network_calls": 0, "persistent_writes": 0},
        )
        self.assertEqual(runtime_log["deployment_commit"], commit)
        self.assertEqual(runtime_log["deployment_id"], deployment_id)
        self.assertEqual(runtime_log["event_type"], "runtime_heartbeat")
        self.assertEqual(runtime_log["runtime_region"], "iad1")
        self.assertEqual(runtime_log["status"], 200)
        self.assertNotIn("monitor-test-secret", json.dumps(result.body))
        self.assertNotIn("monitor-test-secret", json.dumps(runtime_log))

    def test_runtime_log_enrichment_ignores_secrets_and_sanitizes_values(self):
        runtime_log = enrich_runtime_log(
            {"outcome": "health_ok", "status": 200},
            {
                "CRON_SECRET": "cron-private",
                "VERCEL_DEPLOYMENT_ID": "dpl_valid\nforged",
                "VERCEL_ENV": "production\nforged",
                "VERCEL_GIT_COMMIT_SHA": "not-a-commit",
                "VERCEL_REGION": "iad1\nforged",
                "WEBHOOK_SIGNING_SECRET": "webhook-private",
            },
            event_type="webhook_request",
        )

        serialized = json.dumps(runtime_log)
        self.assertEqual(runtime_log["deployment_commit"], "commit-unavailable")
        self.assertEqual(runtime_log["deployment_id"], "deployment-unavailable")
        self.assertEqual(runtime_log["runtime_environment"], "unknown")
        self.assertEqual(runtime_log["runtime_region"], "unknown")
        self.assertNotIn("cron-private", serialized)
        self.assertNotIn("webhook-private", serialized)
        self.assertNotIn("forged", serialized)

    def test_monitor_sanitizes_untrusted_request_id(self):
        result = self.request(
            headers={"authorization": "Bearer monitor-test-secret"},
            environment={"CRON_SECRET": "monitor-test-secret"},
            request_id="unsafe request id\nforged",
        )

        self.assertEqual(result.status, 200)
        self.assertEqual(result.body["request_id"], "request-id-unavailable")
        self.assertEqual(result.log["request_id"], "request-id-unavailable")

    def test_vercel_cron_is_daily_and_targets_monitor_endpoint(self):
        config = json.loads(Path("vercel.json").read_text(encoding="utf-8"))

        self.assertEqual(
            config["crons"],
            [{"path": "/api/monitor", "schedule": "0 14 * * *"}],
        )


if __name__ == "__main__":
    unittest.main()
