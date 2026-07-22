"""Pure dry-run reliability boundary for a webhook-to-CRM workflow."""

from contextlib import contextmanager
from datetime import datetime
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional


BASE_BACKOFF_SECONDS = 1
MAX_BACKOFF_SECONDS = 8
MAX_RETRY_AFTER_SECONDS = 30
REDACTED = "[REDACTED]"


def _is_sensitive_audit_key(key: Any) -> bool:
    normalized = str(key).strip().lower().replace("-", "_")
    exact_sensitive_keys = {
        "api_key",
        "authorization",
        "cookie",
        "password",
        "secret",
        "set_cookie",
        "signature",
        "token",
    }
    sensitive_suffixes = (
        "_api_key",
        "_authorization",
        "_cookie",
        "_password",
        "_secret",
        "_signature",
        "_token",
    )
    return normalized in exact_sensitive_keys or normalized.endswith(
        sensitive_suffixes
    )


def redact_for_audit(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: REDACTED if _is_sensitive_audit_key(key) else redact_for_audit(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_for_audit(item) for item in value]
    return value


class SQLiteLedger:
    def __init__(self, database_path: str):
        self.database_path = str(database_path)
        if self.database_path != ":memory:":
            Path(self.database_path).expanduser().parent.mkdir(
                parents=True,
                exist_ok=True,
            )
        self.connection = sqlite3.connect(
            self.database_path,
            isolation_level=None,
            timeout=5.0,
        )
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self._initialize_schema()

    @property
    def durable(self) -> bool:
        return self.database_path != ":memory:"

    def _initialize_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS event_ledger (
                idempotency_key TEXT PRIMARY KEY,
                payload_fingerprint TEXT NOT NULL,
                state TEXT NOT NULL CHECK (
                    state IN (
                        'processing',
                        'succeeded',
                        'retry_exhausted',
                        'permanent_failed'
                    )
                ),
                replay_count INTEGER NOT NULL DEFAULT 0 CHECK (replay_count >= 0),
                total_attempts INTEGER NOT NULL DEFAULT 0 CHECK (total_attempts >= 0)
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT NOT NULL,
                action TEXT NOT NULL,
                details_json TEXT NOT NULL,
                FOREIGN KEY (idempotency_key)
                    REFERENCES event_ledger(idempotency_key)
            );
            """
        )

    @contextmanager
    def atomic(self):
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.connection.rollback()
            raise
        else:
            self.connection.commit()

    def event(self, idempotency_key: str):
        return self.connection.execute(
            """
            SELECT idempotency_key, payload_fingerprint, state,
                   replay_count, total_attempts
            FROM event_ledger
            WHERE idempotency_key = ?
            """,
            (idempotency_key,),
        ).fetchone()

    def create_event(self, idempotency_key: str, payload_fingerprint: str) -> None:
        self.connection.execute(
            """
            INSERT INTO event_ledger (
                idempotency_key,
                payload_fingerprint,
                state,
                replay_count,
                total_attempts
            ) VALUES (?, ?, 'processing', 0, 0)
            """,
            (idempotency_key, payload_fingerprint),
        )

    def authorize_replay(self, idempotency_key: str) -> int:
        self.connection.execute(
            """
            UPDATE event_ledger
            SET state = 'processing', replay_count = replay_count + 1
            WHERE idempotency_key = ? AND state = 'retry_exhausted'
            """,
            (idempotency_key,),
        )
        return int(self.event(idempotency_key)["replay_count"])

    def finish_event(
        self,
        idempotency_key: str,
        state: str,
        attempts_in_run: int,
    ) -> None:
        self.connection.execute(
            """
            UPDATE event_ledger
            SET state = ?, total_attempts = total_attempts + ?
            WHERE idempotency_key = ?
            """,
            (state, attempts_in_run, idempotency_key),
        )

    def record_audit(
        self,
        idempotency_key: str,
        action: str,
        details: Dict[str, Any],
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO audit_log (idempotency_key, action, details_json)
            VALUES (?, ?, ?)
            """,
            (
                idempotency_key,
                action,
                json.dumps(
                    redact_for_audit(details),
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                ),
            ),
        )

    def last_audit_sequence(self) -> int:
        row = self.connection.execute(
            "SELECT COALESCE(MAX(sequence), 0) AS sequence FROM audit_log"
        ).fetchone()
        return int(row["sequence"])

    def audit_since(self, sequence: int) -> List[Dict[str, Any]]:
        rows = self.connection.execute(
            """
            SELECT sequence, idempotency_key, action, details_json
            FROM audit_log
            WHERE sequence > ?
            ORDER BY sequence
            """,
            (sequence,),
        ).fetchall()
        return [
            {
                "action": row["action"],
                "details": json.loads(row["details_json"]),
                "idempotency_key": row["idempotency_key"],
                "sequence": row["sequence"],
            }
            for row in rows
        ]

    def close(self) -> None:
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, exception_type, exception, traceback) -> None:
        self.close()


class WebhookValidationError(ValueError):
    def __init__(self, issues: List[str]):
        super().__init__("; ".join(issues))
        self.issues = issues


class WebhookAuthenticationError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def verify_webhook_signature(raw_body: bytes, signature: str, secret: str) -> None:
    if not secret:
        raise WebhookAuthenticationError("missing_signing_secret")
    if not signature or not signature.strip():
        raise WebhookAuthenticationError("missing_signature")

    scheme, separator, supplied_digest = signature.strip().partition("=")
    valid_format = (
        separator == "="
        and scheme.lower() == "sha256"
        and len(supplied_digest) == 64
        and all(character in "0123456789abcdefABCDEF" for character in supplied_digest)
    )
    comparison_digest = supplied_digest.lower() if valid_format else "0" * 64
    expected_digest = hmac.new(
        secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()
    signature_matches = hmac.compare_digest(expected_digest, comparison_digest)
    if not valid_format or not signature_matches:
        raise WebhookAuthenticationError("invalid_signature")


def _attempt(
    number: int,
    classification: str,
    code: str,
    status: str,
) -> Dict[str, Any]:
    return {
        "attempt": number,
        "classification": classification,
        "code": code,
        "status": status,
    }


def retry_policy_metadata(max_attempts: int) -> Dict[str, Any]:
    return {
        "base_backoff_seconds": BASE_BACKOFF_SECONDS,
        "delay_mode": "record_only",
        "max_attempts": max_attempts,
        "max_backoff_seconds": MAX_BACKOFF_SECONDS,
        "max_retry_after_seconds": MAX_RETRY_AFTER_SECONDS,
    }


def _retry_attempt(
    number: int,
    max_attempts: int,
    code: str,
    http_status: int,
    retry_after_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    backoff_seconds = min(
        MAX_BACKOFF_SECONDS,
        BASE_BACKOFF_SECONDS * (2 ** (number - 1)),
    )
    retry_after_capped = (
        retry_after_seconds is not None
        and retry_after_seconds > MAX_RETRY_AFTER_SECONDS
    )
    bounded_retry_after = (
        min(retry_after_seconds, MAX_RETRY_AFTER_SECONDS)
        if retry_after_seconds is not None
        else None
    )
    retry_scheduled = number < max_attempts
    if not retry_scheduled:
        delay_seconds = None
        source = "attempt_limit"
    elif bounded_retry_after is not None and bounded_retry_after >= backoff_seconds:
        delay_seconds = bounded_retry_after
        source = "retry_after"
    else:
        delay_seconds = backoff_seconds
        source = "exponential_backoff"

    attempt = _attempt(number, "retryable", code, "failed")
    attempt["http_status"] = http_status
    attempt["retry"] = {
        "backoff_seconds": backoff_seconds,
        "delay_seconds": delay_seconds,
        "retry_after_capped": retry_after_capped,
        "retry_after_seconds": bounded_retry_after,
        "scheduled": retry_scheduled,
        "source": source,
    }
    return attempt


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
            parsed_timestamp = datetime.fromisoformat(
                occurred_at.replace("Z", "+00:00")
            )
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
    ledger: SQLiteLedger,
    scenario: str,
    max_attempts: int,
    allow_replay: bool = False,
    authentication: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    prepared = normalize_event(raw_event)
    key = prepared["idempotency_key"]
    fingerprint = prepared["payload_fingerprint"]
    result = dict(prepared)
    result["attempts"] = []

    safe_authentication = authentication or {
        "algorithm": "hmac-sha256",
        "signature": "[REDACTED]",
        "verified": True,
    }

    with ledger.atomic():
        event = ledger.event(key)
        if event is None:
            ledger.create_event(key, fingerprint)
            ledger.record_audit(key, "authentication_verified", safe_authentication)
            ledger.record_audit(
                key,
                "event_claimed",
                {"payload_fingerprint": fingerprint},
            )
        else:
            ledger.record_audit(key, "authentication_verified", safe_authentication)
            if event["payload_fingerprint"] != fingerprint:
                result["outcome"] = "idempotency_conflict"
                result["failure"] = {
                    "classification": "non_retryable",
                    "code": "idempotency_payload_mismatch",
                }
                ledger.record_audit(
                    key,
                    "idempotency_conflict",
                    {"incoming_payload_fingerprint": fingerprint},
                )
                return result
            if event["state"] == "succeeded":
                result["outcome"] = "duplicate_suppressed"
                ledger.record_audit(key, "duplicate_suppressed", {})
                return result
            if event["state"] == "retry_exhausted" and not allow_replay:
                result["outcome"] = "retry_exhausted"
                result["failure"] = {
                    "classification": "operator_action_required",
                    "code": "explicit_replay_required",
                }
                ledger.record_audit(key, "replay_blocked", {})
                return result
            if event["state"] == "retry_exhausted":
                replay_number = ledger.authorize_replay(key)
                result["replay"] = {
                    "authorized": True,
                    "number": replay_number,
                    "prior_outcome": "retry_exhausted",
                }
                ledger.record_audit(
                    key,
                    "replay_authorized",
                    {"replay_number": replay_number},
                )
            elif event["state"] == "permanent_failed":
                result["outcome"] = "failed"
                result["failure"] = {
                    "classification": "non_retryable",
                    "code": "prior_permanent_failure",
                }
                ledger.record_audit(key, "permanent_failure_suppressed", {})
                return result
            else:
                result["outcome"] = "failed"
                result["failure"] = {
                    "classification": "non_retryable",
                    "code": "event_already_processing",
                }
                ledger.record_audit(key, "concurrent_processing_suppressed", {})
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
                ledger.record_audit(
                    key,
                    "crm_attempt",
                    result["attempts"][-1],
                )
                ledger.finish_event(key, "permanent_failed", 1)
                ledger.record_audit(key, "event_permanently_failed", {})
                return result

            if scenario == "transient-always" or (
                scenario in {"transient-once", "transient-500-once"}
                and attempt_number == 1
            ):
                result["attempts"].append(
                    _retry_attempt(
                        attempt_number,
                        max_attempts,
                        "http_500",
                        500,
                    )
                )
                ledger.record_audit(
                    key,
                    "crm_attempt",
                    result["attempts"][-1],
                )
                continue

            if scenario == "rate-limit-once" and attempt_number == 1:
                result["attempts"].append(
                    _retry_attempt(
                        attempt_number,
                        max_attempts,
                        "http_429",
                        429,
                        retry_after_seconds=4,
                    )
                )
                ledger.record_audit(
                    key,
                    "crm_attempt",
                    result["attempts"][-1],
                )
                continue

            result["attempts"].append(
                _attempt(attempt_number, "success", "dry_run_write", "succeeded")
            )
            result["outcome"] = "would_write"
            ledger.record_audit(key, "crm_attempt", result["attempts"][-1])
            ledger.finish_event(key, "succeeded", len(result["attempts"]))
            ledger.record_audit(key, "event_succeeded", {})
            return result

        result["outcome"] = "retry_exhausted"
        ledger.finish_event(key, "retry_exhausted", len(result["attempts"]))
        ledger.record_audit(
            key,
            "retry_exhausted",
            {"attempts_in_run": len(result["attempts"])},
        )
        return result
