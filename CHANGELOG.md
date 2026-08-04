# Changelog

All notable changes to this independent technical sample are documented here.

> **Release decision:** no tag or GitHub release has been created. `0.2.0` is an
> unreleased draft-branch checkpoint. Tagging waits for PR review/merge and a
> fresh setup plus public/default-branch inspection; the simulated CRM boundary
> remains explicit after any release.

## Unreleased

### Added

- A dependency-free Vercel preview API with fail-closed HMAC authentication,
  bounded request/query inputs, security headers, and payload-free structured
  runtime logs.
- API regression coverage and reviewer reproduction/handoff documentation.
- An authenticated once-daily Vercel Cron heartbeat with no outbound network
  call or persistent write, plus sanitized deployment metadata in runtime logs.

### Clarified

- The preview ledger is scoped to one request and is not evidence of durable
  cross-invocation idempotency, CRM delivery, alerting, or a production SLO.
- A registered cron or successful heartbeat is synthetic runtime evidence only;
  it is not customer traffic, sustained availability, adoption, or incident
  response.

## 0.2.0 — 2026-07-22

### Added

- HMAC-SHA256 verification of the exact raw body with constant-time digest
  comparison and structured missing/invalid signature failures.
- Atomic SQLite event and audit ledger with durable duplicate suppression,
  payload-conflict detection, and restart-safe state.
- Explicit operator-gated replay after durable retry exhaustion.
- Deterministic HTTP 500 and HTTP 429 simulations with bounded exponential
  backoff and `Retry-After` evidence; delays remain record-only.
- Recursive sensitive-field redaction before audit persistence.
- Security, architecture, reliability, demo, verification, production-gap, and
  debugging documentation.
- Dependency-free CI verification on pinned action revisions.

### Changed

- The safety output now distinguishes network calls, executed retry delays, and
  rendered secrets.
- Retry exhaustion has its own `retry_exhausted` outcome rather than a generic
  failure.

## Initial sample

- Added an offline webhook-to-CRM dry run with normalization, deterministic
  identity, in-memory duplicate handling, bounded simulated retries, and
  black-box tests.
