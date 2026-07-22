import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import reliability


SAMPLE_DIR = Path(__file__).resolve().parents[1]
CLI = SAMPLE_DIR / "demo.py"
SIGNING_SECRET = "demo-test-signing-secret"


def signature_for(raw_body, secret=SIGNING_SECRET):
    digest = hmac.new(
        secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return "sha256=" + digest


def valid_event():
    return {
        "event_id": "evt_20260717_001",
        "event_type": "contact.upserted",
        "occurred_at": "2026-07-17T09:15:00+07:00",
        "contact": {
            "email": "  BUYER@Example.COM ",
            "full_name": "  Ada Lovelace  ",
            "company": "  Analytical Engines  ",
        },
    }


class DemoContractTests(unittest.TestCase):
    def run_demo(
        self,
        event=None,
        *arguments,
        environment=None,
        ledger_path=None,
        signature="valid",
        signing_secret=SIGNING_SECRET,
    ):
        event = valid_event() if event is None else event
        with tempfile.TemporaryDirectory() as temporary_directory:
            input_path = Path(temporary_directory) / "webhook.json"
            raw_body = json.dumps(event)
            input_path.write_text(raw_body, encoding="utf-8")
            effective_environment = (environment or os.environ).copy()
            effective_environment["WEBHOOK_SIGNING_SECRET"] = signing_secret
            signature_arguments = []
            if signature is not None:
                signature_value = (
                    signature_for(raw_body, signing_secret)
                    if signature == "valid"
                    else signature
                )
                signature_arguments = ["--signature", signature_value]
            ledger_arguments = (
                ["--ledger", str(ledger_path)] if ledger_path is not None else []
            )
            completed = subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "--input",
                    str(input_path),
                    *signature_arguments,
                    *ledger_arguments,
                    *arguments,
                ],
                check=False,
                capture_output=True,
                text=True,
                env=effective_environment,
            )

        try:
            output = json.loads(completed.stdout)
        except json.JSONDecodeError:
            output = None
        return completed, output

    def test_sqlite_ledger_suppresses_duplicate_after_cli_restart(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            ledger_path = Path(temporary_directory) / "state" / "ledger.sqlite3"

            first_completed, first_output = self.run_demo(ledger_path=ledger_path)
            second_completed, second_output = self.run_demo(ledger_path=ledger_path)

            self.assertEqual(first_completed.returncode, 0, first_completed.stderr)
            self.assertEqual(second_completed.returncode, 0, second_completed.stderr)
            self.assertEqual(first_output["runs"][0]["outcome"], "would_write")
            self.assertEqual(
                second_output["runs"][0]["outcome"], "duplicate_suppressed"
            )
            self.assertEqual(second_output["runs"][0]["attempts"], [])
            self.assertEqual(
                first_output["ledger"],
                {"backend": "sqlite", "durable": True},
            )
            self.assertEqual(
                [entry["action"] for entry in first_output["audit"]],
                [
                    "authentication_verified",
                    "event_claimed",
                    "crm_attempt",
                    "event_succeeded",
                ],
            )
            self.assertEqual(
                [entry["action"] for entry in second_output["audit"]],
                ["authentication_verified", "duplicate_suppressed"],
            )

            with sqlite3.connect(ledger_path) as connection:
                integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
                event_row = connection.execute(
                    "SELECT state, replay_count FROM event_ledger"
                ).fetchone()
                audit_count = connection.execute(
                    "SELECT COUNT(*) FROM audit_log"
                ).fetchone()[0]

            self.assertEqual(integrity, "ok")
            self.assertEqual(event_row, ("succeeded", 0))
            self.assertEqual(audit_count, 6)

    def test_changed_payload_conflicts_with_durable_event_identity(self):
        changed_event = valid_event()
        changed_event["contact"]["company"] = "A Different Company"

        with tempfile.TemporaryDirectory() as temporary_directory:
            ledger_path = Path(temporary_directory) / "ledger.sqlite3"
            first_completed, _ = self.run_demo(ledger_path=ledger_path)
            conflict_completed, conflict_output = self.run_demo(
                changed_event,
                ledger_path=ledger_path,
            )

        self.assertEqual(first_completed.returncode, 0, first_completed.stderr)
        self.assertEqual(conflict_completed.returncode, 1, conflict_completed.stderr)
        self.assertEqual(
            conflict_output["runs"][0]["outcome"], "idempotency_conflict"
        )
        self.assertEqual(conflict_output["runs"][0]["attempts"], [])

    def test_retry_exhaustion_requires_explicit_safe_replay(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            ledger_path = Path(temporary_directory) / "ledger.sqlite3"
            exhausted_completed, exhausted_output = self.run_demo(
                None,
                "--scenario",
                "transient-always",
                "--max-attempts",
                "2",
                ledger_path=ledger_path,
            )
            blocked_completed, blocked_output = self.run_demo(
                ledger_path=ledger_path
            )
            replay_completed, replay_output = self.run_demo(
                None,
                "--replay-exhausted",
                ledger_path=ledger_path,
            )
            duplicate_completed, duplicate_output = self.run_demo(
                ledger_path=ledger_path
            )

            self.assertEqual(
                exhausted_completed.returncode, 1, exhausted_completed.stderr
            )
            self.assertEqual(blocked_completed.returncode, 1, blocked_completed.stderr)
            self.assertEqual(replay_completed.returncode, 0, replay_completed.stderr)
            self.assertEqual(
                duplicate_completed.returncode, 0, duplicate_completed.stderr
            )

            with sqlite3.connect(ledger_path) as connection:
                event_row = connection.execute(
                    "SELECT state, replay_count, total_attempts FROM event_ledger"
                ).fetchone()

        self.assertEqual(
            exhausted_output["runs"][0]["outcome"], "retry_exhausted"
        )
        self.assertEqual(
            blocked_output["runs"][0]["outcome"], "retry_exhausted"
        )
        self.assertEqual(blocked_output["runs"][0]["attempts"], [])
        self.assertEqual(
            blocked_output["runs"][0]["failure"],
            {
                "classification": "operator_action_required",
                "code": "explicit_replay_required",
            },
        )
        self.assertEqual(replay_output["runs"][0]["outcome"], "would_write")
        self.assertEqual(
            replay_output["runs"][0]["replay"],
            {
                "authorized": True,
                "number": 1,
                "prior_outcome": "retry_exhausted",
            },
        )
        self.assertIn(
            "replay_authorized",
            [entry["action"] for entry in replay_output["audit"]],
        )
        self.assertEqual(
            duplicate_output["runs"][0]["outcome"], "duplicate_suppressed"
        )
        self.assertEqual(event_row, ("succeeded", 1, 3))

    def test_valid_hmac_signature_is_verified_before_processing(self):
        completed, output = self.run_demo()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            output["authentication"],
            {
                "algorithm": "hmac-sha256",
                "signature": "[REDACTED]",
                "verified": True,
            },
        )

    def test_invalid_hmac_signature_is_rejected_without_processing(self):
        completed, output = self.run_demo(signature="sha256=" + ("0" * 64))

        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIsNotNone(output, completed.stderr)
        self.assertEqual(output["error"]["code"], "invalid_signature")
        self.assertNotIn("runs", output)

    def test_missing_hmac_signature_is_rejected_without_processing(self):
        completed, output = self.run_demo(signature=None)

        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertEqual(output["error"]["code"], "missing_signature")
        self.assertNotIn("runs", output)

    def test_valid_webhook_is_normalized_into_safe_crm_dry_run(self):
        completed, output = self.run_demo()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(output["mode"], "dry-run")
        self.assertEqual(output["schema_version"], "2.0")
        self.assertEqual(output["source"], "webhook")
        self.assertEqual(
            output["safety"],
            {
                "network_calls": 0,
                "retry_delays_executed": 0,
                "secrets_rendered": False,
            },
        )
        self.assertEqual(output["runs"][0]["outcome"], "would_write")
        self.assertEqual(
            output["runs"][0]["crm_payload"],
            {
                "company": "Analytical Engines",
                "email": "buyer@example.com",
                "external_event_id": "evt_20260717_001",
                "full_name": "Ada Lovelace",
                "source_event_type": "contact.upserted",
            },
        )
        self.assertEqual(
            output["runs"][0]["attempts"],
            [
                {
                    "attempt": 1,
                    "classification": "success",
                    "code": "dry_run_write",
                    "status": "succeeded",
                }
            ],
        )

    def test_retry_attempt_limit_above_safety_cap_is_rejected(self):
        completed, output = self.run_demo(None, "--max-attempts", "11")

        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertEqual(
            output["error"],
            {
                "code": "invalid_arguments",
                "issues": ["max-attempts must be between 1 and 10"],
            },
        )
        self.assertNotIn("runs", output)

    def test_equivalent_payloads_have_deterministic_identity(self):
        first_event = valid_event()
        second_event = {
            "contact": {
                "company": "Analytical Engines",
                "full_name": "Ada Lovelace",
                "email": "buyer@example.com",
            },
            "occurred_at": "2026-07-17T09:15:00+07:00",
            "event_type": "contact.upserted",
            "event_id": "evt_20260717_001",
        }

        first_completed, first_output = self.run_demo(first_event)
        second_completed, second_output = self.run_demo(second_event)

        self.assertEqual(first_completed.returncode, 0, first_completed.stderr)
        self.assertEqual(second_completed.returncode, 0, second_completed.stderr)
        self.assertEqual(
            first_output["runs"][0]["idempotency_key"],
            second_output["runs"][0]["idempotency_key"],
        )
        self.assertEqual(
            first_output["runs"][0]["payload_fingerprint"],
            second_output["runs"][0]["payload_fingerprint"],
        )

    def test_duplicate_delivery_is_suppressed_without_second_crm_attempt(self):
        completed, output = self.run_demo(None, "--repeat", "2")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            [run["outcome"] for run in output["runs"]],
            ["would_write", "duplicate_suppressed"],
        )
        self.assertEqual(output["runs"][1]["attempts"], [])
        self.assertEqual(
            output["runs"][0]["idempotency_key"],
            output["runs"][1]["idempotency_key"],
        )

    def test_reused_event_id_with_changed_payload_is_a_non_retryable_conflict(self):
        first_event = valid_event()
        changed_event = valid_event()
        changed_event["contact"]["company"] = "A Different Company"

        completed, output = self.run_demo([first_event, changed_event])

        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertEqual(output["runs"][0]["outcome"], "would_write")
        self.assertEqual(output["runs"][1]["outcome"], "idempotency_conflict")
        self.assertEqual(output["runs"][1]["attempts"], [])
        self.assertEqual(
            output["runs"][1]["failure"],
            {
                "classification": "non_retryable",
                "code": "idempotency_payload_mismatch",
            },
        )

    def test_transient_http_500_is_visible_then_succeeds(self):
        completed, output = self.run_demo(
            None, "--scenario", "transient-500-once"
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(output["runs"][0]["outcome"], "would_write")
        self.assertEqual(
            output["runs"][0]["attempts"],
            [
                {
                    "attempt": 1,
                    "classification": "retryable",
                    "code": "http_500",
                    "http_status": 500,
                    "retry": {
                        "backoff_seconds": 1,
                        "delay_seconds": 1,
                        "retry_after_capped": False,
                        "retry_after_seconds": None,
                        "scheduled": True,
                        "source": "exponential_backoff",
                    },
                    "status": "failed",
                },
                {
                    "attempt": 2,
                    "classification": "success",
                    "code": "dry_run_write",
                    "status": "succeeded",
                },
            ],
        )

    def test_http_429_retry_after_is_recorded_then_succeeds_without_sleeping(self):
        completed, output = self.run_demo(
            None, "--scenario", "rate-limit-once"
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(output["runs"][0]["outcome"], "would_write")
        self.assertEqual(
            output["runs"][0]["attempts"],
            [
                {
                    "attempt": 1,
                    "classification": "retryable",
                    "code": "http_429",
                    "http_status": 429,
                    "retry": {
                        "backoff_seconds": 1,
                        "delay_seconds": 4,
                        "retry_after_capped": False,
                        "retry_after_seconds": 4,
                        "scheduled": True,
                        "source": "retry_after",
                    },
                    "status": "failed",
                },
                {
                    "attempt": 2,
                    "classification": "success",
                    "code": "dry_run_write",
                    "status": "succeeded",
                },
            ],
        )
        self.assertEqual(
            output["retry_policy"],
            {
                "base_backoff_seconds": 1,
                "delay_mode": "record_only",
                "max_attempts": 3,
                "max_backoff_seconds": 8,
                "max_retry_after_seconds": 30,
            },
        )

    def test_non_retryable_failure_stops_after_first_attempt(self):
        completed, output = self.run_demo(None, "--scenario", "permanent")

        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertEqual(output["runs"][0]["outcome"], "failed")
        self.assertEqual(
            output["runs"][0]["attempts"],
            [
                {
                    "attempt": 1,
                    "classification": "non_retryable",
                    "code": "invalid_crm_mapping",
                    "status": "failed",
                }
            ],
        )

    def test_retryable_failure_is_bounded_by_max_attempts(self):
        completed, output = self.run_demo(
            None,
            "--scenario",
            "transient-always",
            "--max-attempts",
            "3",
        )

        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertEqual(output["runs"][0]["outcome"], "retry_exhausted")
        self.assertEqual(len(output["runs"][0]["attempts"]), 3)
        self.assertTrue(
            all(
                attempt["classification"] == "retryable"
                for attempt in output["runs"][0]["attempts"]
            )
        )
        self.assertEqual(
            [
                attempt["retry"]["scheduled"]
                for attempt in output["runs"][0]["attempts"]
            ],
            [True, True, False],
        )
        self.assertEqual(
            [
                attempt["retry"]["delay_seconds"]
                for attempt in output["runs"][0]["attempts"]
            ],
            [1, 2, None],
        )
        self.assertEqual(
            output["runs"][0]["attempts"][-1]["retry"]["source"],
            "attempt_limit",
        )

    def test_invalid_webhook_returns_structured_validation_error(self):
        event = valid_event()
        del event["contact"]["email"]

        completed, output = self.run_demo(event)

        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertEqual(
            output,
            {
                "error": {
                    "code": "invalid_webhook",
                    "issues": ["contact.email is required"],
                },
                "mode": "dry-run",
                "safety": {
                    "network_calls": 0,
                    "retry_delays_executed": 0,
                    "secrets_rendered": False,
                },
            },
        )

    def test_timezone_naive_timestamp_is_rejected(self):
        event = valid_event()
        event["occurred_at"] = "2026-07-17T09:15:00"

        completed, output = self.run_demo(event)

        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIsNotNone(output, completed.stderr)
        self.assertEqual(
            output["error"]["issues"],
            ["occurred_at must be an ISO 8601 timestamp with a timezone"],
        )

    def test_supplied_signing_secret_and_signature_never_reach_output_or_sqlite(self):
        signing_secret = "DO_NOT_RENDER_THIS_SIGNING_SECRET_7f3a"
        supplied_signature = signature_for(json.dumps(valid_event()), signing_secret)
        environment = os.environ.copy()
        environment["CRM_API_TOKEN"] = "DO_NOT_RENDER_THIS_SECRET"

        with tempfile.TemporaryDirectory() as temporary_directory:
            ledger_path = Path(temporary_directory) / "ledger.sqlite3"
            completed, output = self.run_demo(
                environment=environment,
                ledger_path=ledger_path,
                signing_secret=signing_secret,
            )
            database_bytes = ledger_path.read_bytes()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        combined_output = completed.stdout + completed.stderr
        self.assertNotIn("DO_NOT_RENDER_THIS_SECRET", combined_output)
        self.assertNotIn(signing_secret, combined_output)
        self.assertNotIn(supplied_signature, combined_output)
        self.assertNotIn(b"DO_NOT_RENDER_THIS_SECRET", database_bytes)
        self.assertNotIn(signing_secret.encode("utf-8"), database_bytes)
        self.assertNotIn(supplied_signature.encode("utf-8"), database_bytes)
        self.assertEqual(output["authentication"]["signature"], "[REDACTED]")
        self.assertIn("secrets_rendered", output["safety"])
        self.assertFalse(output["safety"]["secrets_rendered"])

    def test_audit_storage_recursively_redacts_sensitive_fields(self):
        sensitive_value = "never-store-this-value"
        with reliability.SQLiteLedger(":memory:") as ledger:
            with ledger.atomic():
                ledger.create_event("key", "fingerprint")
                ledger.record_audit(
                    "key",
                    "security_check",
                    {
                        "signing_secret": sensitive_value,
                        "nested": {
                            "authorization": sensitive_value,
                            "safe_field": "kept",
                            "signature": sensitive_value,
                        },
                    },
                )
            audit = ledger.audit_since(0)

        self.assertEqual(
            audit[0]["details"],
            {
                "nested": {
                    "authorization": "[REDACTED]",
                    "safe_field": "kept",
                    "signature": "[REDACTED]",
                },
                "signing_secret": "[REDACTED]",
            },
        )

    def test_demo_completes_when_python_network_events_are_forbidden(self):
        event = valid_event()
        with tempfile.TemporaryDirectory() as temporary_directory:
            input_path = Path(temporary_directory) / "webhook.json"
            raw_body = json.dumps(event)
            input_path.write_text(raw_body, encoding="utf-8")
            guard = """
import runpy
import sys

def deny_network(event, args):
    if event.startswith('socket.'):
        raise RuntimeError('network access forbidden by test')

input_path, cli_path = sys.argv[1], sys.argv[2]
sys.addaudithook(deny_network)
sys.argv = [
    'demo.py',
    '--input', input_path,
    '--signature', sys.argv[3],
]
runpy.run_path(cli_path, run_name='__main__')
"""
            environment = os.environ.copy()
            environment["WEBHOOK_SIGNING_SECRET"] = SIGNING_SECRET
            completed = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    guard,
                    str(input_path),
                    str(CLI),
                    signature_for(raw_body),
                ],
                check=False,
                capture_output=True,
                text=True,
                env=environment,
            )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["safety"]["network_calls"], 0)


if __name__ == "__main__":
    unittest.main()
