#!/usr/bin/env python3
"""CLI for the webhook-to-CRM reliability dry run."""

import argparse
import json
from pathlib import Path
import sys


SAMPLE_DIR = Path(__file__).resolve().parent
if str(SAMPLE_DIR) not in sys.path:
    sys.path.insert(0, str(SAMPLE_DIR))

from reliability import WebhookValidationError, process_event  # noqa: E402


SAFETY = {"network_calls": 0, "secrets_used": False}


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Run a local webhook-to-CRM reliability demonstration."
    )
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument(
        "--scenario",
        choices=("success", "transient-once", "transient-always", "permanent"),
        default="success",
    )
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--max-attempts", type=int, default=3)
    return parser.parse_args()


def print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def main():
    arguments = parse_arguments()
    if arguments.repeat < 1 or arguments.max_attempts < 1:
        print_json(
            {
                "error": {
                    "code": "invalid_arguments",
                    "issues": ["repeat and max-attempts must be positive integers"],
                },
                "mode": "dry-run",
                "safety": SAFETY,
            }
        )
        return 2

    try:
        input_value = json.loads(arguments.input.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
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
    ledger = {}
    try:
        runs = [
            process_event(event, ledger, arguments.scenario, arguments.max_attempts)
            for event in events
        ]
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
        "mode": "dry-run",
        "retry_policy": {"max_attempts": arguments.max_attempts},
        "runs": runs,
        "safety": SAFETY,
        "schema_version": "1.0",
        "source": "webhook",
    }
    print_json(output)
    if any(run["outcome"] in {"failed", "idempotency_conflict"} for run in runs):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
