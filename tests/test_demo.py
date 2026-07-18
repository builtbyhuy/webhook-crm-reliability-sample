import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SAMPLE_DIR = Path(__file__).resolve().parents[1]
CLI = SAMPLE_DIR / "demo.py"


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
    def run_demo(self, event=None, *arguments, environment=None):
        event = valid_event() if event is None else event
        with tempfile.TemporaryDirectory() as temporary_directory:
            input_path = Path(temporary_directory) / "webhook.json"
            input_path.write_text(json.dumps(event), encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, str(CLI), "--input", str(input_path), *arguments],
                check=False,
                capture_output=True,
                text=True,
                env=environment,
            )

        try:
            output = json.loads(completed.stdout)
        except json.JSONDecodeError:
            output = None
        return completed, output

    def test_valid_webhook_is_normalized_into_safe_crm_dry_run(self):
        completed, output = self.run_demo()

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(output["mode"], "dry-run")
        self.assertEqual(output["source"], "webhook")
        self.assertEqual(output["safety"], {"network_calls": 0, "secrets_used": False})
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

    def test_retryable_failure_is_visible_then_succeeds(self):
        completed, output = self.run_demo(None, "--scenario", "transient-once")

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(output["runs"][0]["outcome"], "would_write")
        self.assertEqual(
            output["runs"][0]["attempts"],
            [
                {
                    "attempt": 1,
                    "classification": "retryable",
                    "code": "simulated_timeout",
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
        self.assertEqual(output["runs"][0]["outcome"], "failed")
        self.assertEqual(len(output["runs"][0]["attempts"]), 3)
        self.assertTrue(
            all(
                attempt["classification"] == "retryable"
                for attempt in output["runs"][0]["attempts"]
            )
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
                "safety": {"network_calls": 0, "secrets_used": False},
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

    def test_environment_secret_is_neither_used_nor_rendered(self):
        environment = os.environ.copy()
        environment["CRM_API_TOKEN"] = "DO_NOT_RENDER_THIS_SECRET"

        completed, output = self.run_demo(environment=environment)

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertNotIn("DO_NOT_RENDER_THIS_SECRET", completed.stdout)
        self.assertEqual(output["safety"]["secrets_used"], False)

    def test_demo_completes_when_python_network_events_are_forbidden(self):
        event = valid_event()
        with tempfile.TemporaryDirectory() as temporary_directory:
            input_path = Path(temporary_directory) / "webhook.json"
            input_path.write_text(json.dumps(event), encoding="utf-8")
            guard = """
import runpy
import sys

def deny_network(event, args):
    if event.startswith('socket.'):
        raise RuntimeError('network access forbidden by test')

input_path, cli_path = sys.argv[1], sys.argv[2]
sys.addaudithook(deny_network)
sys.argv = ['demo.py', '--input', input_path]
runpy.run_path(cli_path, run_name='__main__')
"""
            completed = subprocess.run(
                [sys.executable, "-c", guard, str(input_path), str(CLI)],
                check=False,
                capture_output=True,
                text=True,
            )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["safety"]["network_calls"], 0)


if __name__ == "__main__":
    unittest.main()
