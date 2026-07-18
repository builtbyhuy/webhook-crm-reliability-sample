"""Pure dry-run reliability boundary for a webhook-to-CRM workflow."""

from datetime import datetime
import hashlib
import json
from typing import Any, Dict, List, MutableMapping


class WebhookValidationError(ValueError):
    def __init__(self, issues: List[str]):
        super().__init__("; ".join(issues))
        self.issues = issues


def _attempt(number: int, classification: str, code: str, status: str) -> Dict[str, Any]:
    return {
        "attempt": number,
        "classification": classification,
        "code": code,
        "status": status,
    }


def normalize_event(raw_event: Any) -> Dict[str, Any]:
    issues = []
    if not isinstance(raw_event, dict):
        raise WebhookValidationError(["payload must be a JSON object"])

    event_id = raw_event.get("event_id")
    if not isinstance(event_id, str) or not event_id.strip():
        issues.append("event_id is required")

    event_type = raw_event.get("event_type")
    if not isinstance(event_type, str) or not event_type.strip():
        issues.append("event_type is required")

    occurred_at = raw_event.get("occurred_at")
    parsed_timestamp = None
    if isinstance(occurred_at, str):
        try:
            parsed_timestamp = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
        except ValueError:
            pass
    if parsed_timestamp is None or parsed_timestamp.utcoffset() is None:
        issues.append("occurred_at must be an ISO 8601 timestamp with a timezone")

    contact = raw_event.get("contact")
    if not isinstance(contact, dict):
        issues.append("contact must be an object")
        contact = {}

    email = contact.get("email")
    if not isinstance(email, str) or not email.strip():
        issues.append("contact.email is required")
    elif email.strip().count("@") != 1:
        issues.append("contact.email must be a valid email address")

    full_name = contact.get("full_name")
    if not isinstance(full_name, str) or not full_name.strip():
        issues.append("contact.full_name is required")

    company = contact.get("company", "")
    if not isinstance(company, str):
        issues.append("contact.company must be a string")

    if issues:
        raise WebhookValidationError(issues)

    crm_payload = {
        "company": company.strip(),
        "email": email.strip().lower(),
        "external_event_id": event_id.strip(),
        "full_name": full_name.strip(),
        "source_event_type": event_type.strip(),
    }
    fingerprint_input = {
        "crm_payload": crm_payload,
        "occurred_at": parsed_timestamp.isoformat(),
    }
    canonical_payload = json.dumps(
        fingerprint_input,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    payload_fingerprint = hashlib.sha256(canonical_payload).hexdigest()
    idempotency_digest = hashlib.sha256(
        ("webhook-contact-v1:" + event_id.strip()).encode("utf-8")
    ).hexdigest()

    return {
        "crm_payload": crm_payload,
        "idempotency_key": "whk_v1_" + idempotency_digest[:24],
        "payload_fingerprint": payload_fingerprint,
    }


def process_event(
    raw_event: Any,
    ledger: MutableMapping[str, str],
    scenario: str,
    max_attempts: int,
) -> Dict[str, Any]:
    prepared = normalize_event(raw_event)
    key = prepared["idempotency_key"]
    fingerprint = prepared["payload_fingerprint"]
    result = dict(prepared)
    result["attempts"] = []

    if key in ledger:
        if ledger[key] == fingerprint:
            result["outcome"] = "duplicate_suppressed"
        else:
            result["outcome"] = "idempotency_conflict"
            result["failure"] = {
                "classification": "non_retryable",
                "code": "idempotency_payload_mismatch",
            }
        return result

    for attempt_number in range(1, max_attempts + 1):
        if scenario == "permanent":
            result["attempts"].append(
                _attempt(
                    attempt_number,
                    "non_retryable",
                    "invalid_crm_mapping",
                    "failed",
                )
            )
            result["outcome"] = "failed"
            return result

        if scenario == "transient-always" or (
            scenario == "transient-once" and attempt_number == 1
        ):
            result["attempts"].append(
                _attempt(attempt_number, "retryable", "simulated_timeout", "failed")
            )
            continue

        result["attempts"].append(
            _attempt(attempt_number, "success", "dry_run_write", "succeeded")
        )
        result["outcome"] = "would_write"
        ledger[key] = fingerprint
        return result

    result["outcome"] = "failed"
    return result
