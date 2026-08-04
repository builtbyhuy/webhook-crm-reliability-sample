# Reliability model

## Invariants

1. Authentication is evaluated against the exact input bytes before JSON parse.
2. One event ID always maps to one idempotency key.
3. One normalized payload always maps to one payload fingerprint.
4. A succeeded key and matching fingerprint never produces another CRM attempt.
5. A matching key and different fingerprint never produces a CRM attempt.
6. Retry count is bounded within one run.
7. Retry exhaustion remains blocked across restarts until explicit replay.
8. Retry delays are evidence only; the sample executes zero sleeps.
9. Event state and audit entries commit or roll back together.
10. Raw secrets, supplied signatures, and contact payloads are not audit fields.

## State transitions

```text
new
  -> processing
      -> succeeded
      -> retry_exhausted
      -> permanent_failed

retry_exhausted
  -- no replay flag --> retry_exhausted (zero attempts)
  -- explicit replay --> processing

succeeded + same fingerprint      -> duplicate_suppressed (zero attempts)
any state + different fingerprint -> idempotency_conflict (zero attempts)
```

SQLite serializes each local transition with `BEGIN IMMEDIATE`. The committed
`processing` state is not expected in the demo because claim and terminal update
share one transaction. The defensive `event_already_processing` branch rejects a
manually introduced or future externally claimed processing row.

## Retry classification

| Simulated condition | Classification | Retry? |
|---|---|---|
| dry-run CRM success | success | no |
| HTTP 500 | retryable | until attempt ceiling |
| HTTP 429 + `Retry-After: 4` | retryable | until attempt ceiling |
| invalid CRM mapping | non-retryable | no |
| idempotency mismatch | non-retryable | no |

For attempt `n`, exponential backoff is `min(8, 1 * 2^(n-1))` seconds. The CLI
accepts an attempt ceiling from 1 through 10. A numeric `Retry-After` is capped at
30 seconds. The chosen delay and its source are stored on the attempt, but
`delay_mode=record_only` means the process never sleeps.

The 429 scenario uses a deterministic value of four seconds. It demonstrates the
decision model; it is not a general HTTP-date or provider-header parser.

## Replay safety

Exhaustion is not treated as absence. Re-running the event without
`--replay-exhausted` returns `explicit_replay_required` and makes no attempt. An
authorized replay increments `replay_count` atomically before trying the simulated
adapter. A later success becomes the same durable succeeded event, so subsequent
delivery is suppressed.

## Failure visibility

Every simulated attempt records:

- attempt number;
- classification and code;
- HTTP status when applicable;
- whether another retry is scheduled;
- computed backoff;
- bounded `Retry-After` value;
- selected record-only delay; and
- the reason no further retry was scheduled.

This is local evidence of deterministic code paths, not evidence of remote CRM
behavior or production reliability.
