# Debugging case study: bounded recovery without duplicate writes

> Synthetic engineering exercise. This is not a client incident or production
> postmortem.

## Problem statement

A fictional contact webhook reaches a CRM boundary more than once. The first
delivery may receive a transient HTTP 500 or 429. A process can restart after
retry exhaustion. The boundary must not turn redelivery or manual replay into an
unbounded or conflicting CRM write.

## Risks identified

The initial in-memory model could demonstrate duplicate suppression only within
one process. A restart forgot successful work, and retry exhaustion had no durable
operator decision. The model also described rate limits but did not expose
`Retry-After` evidence. Finally, there was no source-authenticity boundary.

## Hypotheses

1. Raw-body HMAC verification can reject altered or unsigned input before parse.
2. Event identity and content identity must remain separate to distinguish exact
   redelivery from event-ID reuse.
3. A durable terminal exhaustion state can prevent accidental retry loops across
   restarts.
4. Explicit retry metadata can make 500 and 429 decisions testable without real
   sleeps or network calls.
5. Atomic event and audit writes can keep local evidence consistent if processing
   raises.

## Test-first reproductions

Focused black-box tests were added before each implementation slice:

- valid, invalid, and missing signatures initially failed because the CLI had no
  authentication input;
- HTTP 500/429 metadata and exhaustion tests initially failed because scenarios
  and retry evidence were absent;
- two-process duplicate, conflict, and explicit-replay tests initially failed
  because `--ledger` and durable state did not exist; and
- audit-secret tests initially failed because the safety contract and recursive
  redaction were absent.

Each slice was implemented only after its expected failing test was observed, then
the focused tests and complete suite were rerun.

## Root cause model

The reliability bug is not “webhooks retry.” The unsafe condition is treating a
new delivery attempt, process restart, or operator replay as proof that no prior
side effect exists. Without durable identity and explicit terminal state, the
boundary cannot answer that question safely.

## Implemented local remediation

- Authenticate the exact bytes with HMAC-SHA256 and constant-time digest compare.
- Derive the idempotency key from source event ID and the fingerprint from
  normalized content.
- Serialize local decisions in SQLite and commit event/audit changes atomically.
- Suppress a matching succeeded event and reject a mismatched fingerprint.
- Store `retry_exhausted` across restarts and require `--replay-exhausted`.
- Record bounded backoff and `Retry-After` decisions without executing delays.
- Redact sensitive audit keys before persistence.

## Verification result boundary

Automated tests demonstrate the local state machine on synthetic input and a
simulated CRM adapter. They do not prove a provider signature contract, remote
exactly-once delivery, distributed concurrency behavior, or a production result.
Those remain production gaps, not hidden assumptions.
