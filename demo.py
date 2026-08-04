#!/usr/bin/env python3
"""CLI for the webhook-to-CRM reliability dry run."""

import argparse
import json
import os
from pathlib import Path
import sys


SAMPLE_DIR = Path(__file__).resolve().parent
if str(SAMPLE_DIR) not in sys.path:
    sys.path.insert(0, str(SAMPLE_DIR))

from reliability import (  # noqa: E402
    SQLiteLedger,
    WebhookAuthenticationError,
    WebhookValidationError,
    process_event,
    retry_policy_metadata,
    verify_webhook_signature,
)


SAFETY = {
    "network_calls": 0,
    "retry_delays_executed": 0,
    "secrets_rendered": False,
}
MAX_ATTEMPTS_LIMIT = 10


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Run a local webhook-to-CRM reliability demonstration."
    )
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--signature")
    parser.add_argument("--ledger", default=":memory:")
    parser.add_argument("--replay-exhausted", action="store_true")
    parser.add_argument(
        "--scenario",
        choices=(
            "success",
            "transient-once",
            "transient-500-once",
            "rate-limit-once",
            "transient-always",
            "permanent",
        ),
        default="success",
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--max-attempts", type=int, default=3)
    return parser.parse_args()


def print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def main():
    arguments = parse_arguments()
    argument_issues = []
    if arguments.repeat < 1:
        argument_issues.append("repeat must be a positive integer")
    if not 1 <= arguments.max_attempts <= MAX_ATTEMPTS_LIMIT:
        argument_issues.append("max-attempts must be between 1 and 10")
    if argument_issues:
        print_json(
            {
                "error": {
                    "code": "invalid_arguments",
                    "issues": argument_issues,
                },
                "mode": "dry-run",
                "safety": SAFETY,
            }
        )
        return 2

    try:
        raw_body = arguments.input.read_bytes()
    except OSError as error:
        print_json(
            {
                "error": {"code": "invalid_json", "issues": [str(error)]},
                "mode": "dry-run",
                "safety": SAFETY,
            }
        )
        return 2

    try:
        verify_webhook_signature(
            raw_body,
            arguments.signature,
            os.environ.get("WEBHOOK_SIGNING_SECRET", ""),
        )
    except WebhookAuthenticationError as error:
        print_json(
            {
                "error": {"code": error.code},
                "mode": "dry-run",
                "safety": SAFETY,
            }
        )
        return 2

    try:
        input_value = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        print_json(
            {
                "error": {"code": "invalid_json", "issues": [str(error)]},
                "mode": "dry-run",
                "safety": SAFETY,
            }
        )
        return 2

    events = input_value if isinstance(input_value, list) else [input_value]
    events = events * arguments.repeat
    authentication = {
        "algorithm": "hmac-sha256",
        "signature": "[REDACTED]",
        "verified": True,
    }
    try:
        with SQLiteLedger(arguments.ledger) as ledger:
            audit_start = ledger.last_audit_sequence()
            runs = [
                process_event(
                    event,
                    ledger,
                    arguments.scenario,
                    arguments.max_attempts,
                    allow_replay=arguments.replay_exhausted,
                    authentication=authentication,
                )
                for event in events
            ]
            audit = ledger.audit_since(audit_start)
            ledger_metadata = {
                "backend": "sqlite",
                "durable": ledger.durable,
            }
    except WebhookValidationError as error:
        print_json(
            {
                "error": {"code": "invalid_webhook", "issues": error.issues},
                "mode": "dry-run",
                "safety": SAFETY,
            }
        )
        return 2

    output = {
        "audit": audit,
        "authentication": authentication,
        "ledger": ledger_metadata,
        "mode": "dry-run",
        "retry_policy": retry_policy_metadata(arguments.max_attempts),
        "runs": runs,
        "safety": SAFETY,
        "schema_version": "2.0",
        "source": "webhook",
    }
    print_json(output)
    if any(
        run["outcome"]
        in {"failed", "idempotency_conflict", "retry_exhausted"}
        for run in runs
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
