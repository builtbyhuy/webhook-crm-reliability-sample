"""Testable HTTP boundaries for the deployed webhook reliability dry run."""

import hmac
import json
import os
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Dict, Mapping, Optional
from urllib.parse import parse_qs

from reliability import (
    SQLiteLedger,
    WebhookAuthenticationError,
    WebhookValidationError,
    process_event,
    retry_policy_metadata,
    verify_webhook_signature,
)

ALLOWED_SCENARIOS = {
    "permanent",
    "rate-limit-once",
    "success",
    "transient-500-once",
    "transient-always",
    "transient-once",
}
MAX_ATTEMPTS = 10
MAX_BODY_BYTES = 65_536
MAX_EVENT_BATCH = 10
SAFETY = {
    "network_calls": 0,
    "retry_delays_executed": 0,
    "secrets_rendered": False,
}
SERVICE_NAME = "webhook-reliability-boundary"
SERVICE_VERSION = "1.0"


@dataclass(frozen=True)
class ApiResult:
    status: int
    headers: Dict[str, str]
    body: Dict[str, Any]
    log: Dict[str, Any]


def _headers(extra: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    values = {
        "cache-control": "no-store",
        "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
        "content-type": "application/json; charset=utf-8",
        "referrer-policy": "no-referrer",
        "x-content-type-options": "nosniff",
    }
    if extra:
        values.update({key.lower(): value for key, value in extra.items()})
    return values


def _safe_request_id(request_id: str) -> str:
    candidate = str(request_id).strip()
    if (
        candidate
        and len(candidate) <= 128
        and all(character.isalnum() or character in "-_.:" for character in candidate)
    ):
        return candidate
    return "request-id-unavailable"


def _safe_deployment_commit(value: str) -> str:
    candidate = str(value).strip().lower()
    if 7 <= len(candidate) <= 64 and all(
        character in "0123456789abcdef" for character in candidate
    ):
        return candidate
    return "commit-unavailable"


def _safe_deployment_id(value: str) -> str:
    candidate = str(value).strip()
    suffix = candidate[4:] if candidate.startswith("dpl_") else ""
    if 8 <= len(suffix) <= 76 and suffix.isalnum():
        return candidate
    return "deployment-unavailable"


def _safe_runtime_region(value: str) -> str:
    candidate = str(value).strip().lower()
    if (
        candidate
        and len(candidate) <= 32
        and all(character.isalnum() or character == "-" for character in candidate)
    ):
        return candidate
    return "unknown"


def enrich_runtime_log(
    log: Mapping[str, Any],
    environment: Optional[Mapping[str, str]] = None,
    *,
    event_type: str,
) -> Dict[str, Any]:
    """Bind a payload-free application log to safe platform metadata."""

    effective_environment = os.environ if environment is None else environment
    runtime_environment = effective_environment.get("VERCEL_ENV", "")
    if runtime_environment not in {"development", "preview", "production"}:
        runtime_environment = "unknown"
    safe_event_type = (
        event_type
        if event_type in {"runtime_heartbeat", "webhook_request"}
        else "runtime_event"
    )
    enriched = dict(log)
    enriched.update(
        {
            "deployment_commit": _safe_deployment_commit(
                effective_environment.get("VERCEL_GIT_COMMIT_SHA", "")
            ),
            "deployment_id": _safe_deployment_id(
                effective_environment.get("VERCEL_DEPLOYMENT_ID", "")
            ),
            "event_type": safe_event_type,
            "log_schema_version": "1.0",
            "runtime_environment": runtime_environment,
            "runtime_region": _safe_runtime_region(
                effective_environment.get("VERCEL_REGION", "")
            ),
            "service": SERVICE_NAME,
            "service_version": SERVICE_VERSION,
        }
    )
    return enriched


def _result(
    *,
    status: int,
    method: str,
    request_id: str,
    body: Dict[str, Any],
    outcome: str,
    started_at: float,
    event_count: int = 0,
    extra_headers: Optional[Mapping[str, str]] = None,
) -> ApiResult:
    elapsed_ms = max(0, round((perf_counter() - started_at) * 1000, 3))
    return ApiResult(
        status=status,
        headers=_headers(extra_headers),
        body=body,
        log={
            "duration_ms": elapsed_ms,
            "event_count": event_count,
            "method": method,
            "outcome": outcome,
            "request_id": request_id,
            "service": SERVICE_NAME,
            "status": status,
        },
    )


def _error(
    *,
    status: int,
    code: str,
    method: str,
    request_id: str,
    started_at: float,
    issues=None,
    extra_headers: Optional[Mapping[str, str]] = None,
) -> ApiResult:
    error = {"code": code}
    if issues:
        error["issues"] = list(issues)
    return _result(
        status=status,
        method=method,
        request_id=request_id,
        body={"error": error, "request_id": request_id},
        outcome=code,
        started_at=started_at,
        extra_headers=extra_headers,
    )


def internal_error_result(*, method: str, request_id: str) -> ApiResult:
    """Return a generic failure without exposing exception or request data."""

    return _error(
        status=500,
        code="internal_error",
        method=str(method).upper(),
        request_id=_safe_request_id(request_id),
        started_at=perf_counter(),
    )


def handle_monitor_request(
    *,
    method: str,
    headers: Mapping[str, str],
    environment: Optional[Mapping[str, str]] = None,
    request_id: str,
) -> ApiResult:
    """Return a side-effect-free heartbeat only to the configured Vercel cron."""

    started_at = perf_counter()
    effective_method = str(method).upper()
    safe_request_id = _safe_request_id(request_id)
    effective_environment = os.environ if environment is None else environment

    if effective_method != "GET":
        return _error(
            status=405,
            code="method_not_allowed",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
            extra_headers={"allow": "GET"},
        )

    cron_secret = effective_environment.get("CRON_SECRET", "")
    if not cron_secret:
        return _error(
            status=503,
            code="service_unavailable",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )

    supplied_authorization = _normalized_headers(headers).get("authorization", "")
    expected_authorization = "Bearer " + cron_secret
    try:
        expected_authorization_bytes = expected_authorization.encode("ascii")
    except UnicodeEncodeError:
        return _error(
            status=503,
            code="service_unavailable",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )
    try:
        supplied_authorization_bytes = supplied_authorization.encode("ascii")
    except UnicodeEncodeError:
        supplied_authorization_bytes = b""
    if not hmac.compare_digest(
        supplied_authorization_bytes,
        expected_authorization_bytes,
    ):
        return _error(
            status=401,
            code="invalid_monitor_authorization",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )

    runtime_context = enrich_runtime_log(
        {},
        effective_environment,
        event_type="runtime_heartbeat",
    )
    return _result(
        status=200,
        method=effective_method,
        request_id=safe_request_id,
        body={
            "check": "runtime-heartbeat",
            "deployment_commit": runtime_context["deployment_commit"],
            "deployment_id": runtime_context["deployment_id"],
            "mode": "synthetic-monitor",
            "request_id": safe_request_id,
            "runtime_environment": runtime_context["runtime_environment"],
            "service": SERVICE_NAME,
            "side_effects": {
                "outbound_network_calls": 0,
                "persistent_writes": 0,
            },
            "status": "ok",
            "version": SERVICE_VERSION,
        },
        outcome="heartbeat_ok",
        started_at=started_at,
    )


def _normalized_headers(headers: Mapping[str, str]) -> Dict[str, str]:
    return {str(key).lower(): str(value).strip() for key, value in headers.items()}


def _query_options(query_string: str):
    values = parse_qs(query_string, keep_blank_values=True, strict_parsing=False)
    if set(values) - {"max_attempts", "scenario"}:
        raise ValueError("unknown query parameter")
    if any(len(items) != 1 for items in values.values()):
        raise ValueError("query parameters must appear once")

    scenario = values.get("scenario", ["success"])[0]
    if scenario not in ALLOWED_SCENARIOS:
        raise ValueError("unsupported scenario")

    max_attempts_raw = values.get("max_attempts", ["3"])[0]
    try:
        max_attempts = int(max_attempts_raw)
    except ValueError as error:
        raise ValueError("max_attempts must be an integer") from error
    if not 1 <= max_attempts <= MAX_ATTEMPTS:
        raise ValueError("max_attempts must be between 1 and 10")
    return scenario, max_attempts


def _aggregate_outcome(runs):
    outcomes = {run["outcome"] for run in runs}
    if len(outcomes) == 1:
        return next(iter(outcomes))
    return "mixed"


def handle_api_request(
    *,
    method: str,
    headers: Mapping[str, str],
    raw_body: bytes,
    query_string: str,
    environment: Optional[Mapping[str, str]] = None,
    request_id: str,
) -> ApiResult:
    """Process one HTTP request without coupling tests to a server runtime."""

    started_at = perf_counter()
    effective_method = str(method).upper()
    safe_request_id = _safe_request_id(request_id)
    effective_environment = os.environ if environment is None else environment

    if effective_method == "GET":
        return _result(
            status=200,
            method=effective_method,
            request_id=safe_request_id,
            body={
                "mode": "dry-run",
                "request_id": safe_request_id,
                "service": SERVICE_NAME,
                "status": "ok",
                "version": SERVICE_VERSION,
            },
            outcome="health_ok",
            started_at=started_at,
        )

    if effective_method != "POST":
        return _error(
            status=405,
            code="method_not_allowed",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
            extra_headers={"allow": "GET, POST"},
        )

    normalized_headers = _normalized_headers(headers)
    media_type = normalized_headers.get("content-type", "").split(";", 1)[0].lower()
    if media_type != "application/json":
        return _error(
            status=415,
            code="unsupported_media_type",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )

    if len(raw_body) > MAX_BODY_BYTES:
        return _error(
            status=413,
            code="payload_too_large",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )

    signing_secret = effective_environment.get("WEBHOOK_SIGNING_SECRET", "")
    if not signing_secret:
        return _error(
            status=503,
            code="service_unavailable",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )

    try:
        verify_webhook_signature(
            raw_body,
            normalized_headers.get("x-webhook-signature", ""),
            signing_secret,
        )
    except WebhookAuthenticationError as error:
        return _error(
            status=401,
            code=error.code,
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )

    try:
        scenario, max_attempts = _query_options(query_string)
    except ValueError:
        return _error(
            status=400,
            code="invalid_query_parameter",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _error(
            status=400,
            code="invalid_json",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )

    events = payload if isinstance(payload, list) else [payload]
    if not events:
        return _error(
            status=422,
            code="invalid_webhook",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
            issues=["payload must contain at least one event"],
        )
    if len(events) > MAX_EVENT_BATCH:
        return _error(
            status=413,
            code="event_batch_too_large",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
        )

    authentication = {
        "algorithm": "hmac-sha256",
        "signature": "[REDACTED]",
        "verified": True,
    }
    try:
        with SQLiteLedger(":memory:") as ledger:
            audit_start = ledger.last_audit_sequence()
            runs = [
                process_event(
                    event,
                    ledger,
                    scenario,
                    max_attempts,
                    authentication=authentication,
                )
                for event in events
            ]
            audit = ledger.audit_since(audit_start)
    except WebhookValidationError as error:
        return _error(
            status=422,
            code="invalid_webhook",
            method=effective_method,
            request_id=safe_request_id,
            started_at=started_at,
            issues=error.issues,
        )

    outcome = _aggregate_outcome(runs)
    response_status = 200
    if any(
        run["outcome"] in {"idempotency_conflict", "retry_exhausted"} for run in runs
    ):
        response_status = 409
    elif any(run["outcome"] == "failed" for run in runs):
        response_status = 422

    return _result(
        status=response_status,
        method=effective_method,
        request_id=safe_request_id,
        body={
            "audit": audit,
            "authentication": authentication,
            "ledger": {
                "backend": "sqlite",
                "durability_scope": "single_request",
            },
            "mode": "dry-run",
            "request_id": safe_request_id,
            "retry_policy": retry_policy_metadata(max_attempts),
            "runs": runs,
            "safety": SAFETY,
            "schema_version": "2.0",
            "source": "webhook",
        },
        outcome=outcome,
        started_at=started_at,
        event_count=len(events),
    )
