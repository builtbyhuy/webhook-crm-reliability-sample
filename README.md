# Webhook-to-CRM reliability boundary

> **Independent technical work sample — not client work.** The input is fictional,
> the CRM is simulated, and no production result or customer outcome is claimed.

This compact Python sample shows the reliability boundary I would put between an
incoming contact webhook and a CRM write. It turns untrusted JSON into a small,
structured CRM payload; assigns deterministic event identity; suppresses duplicate
delivery; distinguishes retryable from non-retryable failures; and makes every
attempt visible.

It uses only the Python standard library. It makes no network calls, reads no
credentials, and writes to no CRM. Use synthetic or sanitized input only.

## Scope

The sample deliberately proves one narrow path:

```text
local webhook JSON
  -> validate and normalize
  -> deterministic idempotency key + payload fingerprint
  -> in-memory duplicate/conflict check
  -> bounded retry and failure classification
  -> simulated CRM write result
```

The output includes the normalized CRM payload, idempotency key, payload
fingerprint, attempt history, final outcome, retry limit, and explicit dry-run
safety indicators.

## Run the demo

From this directory:

```bash
python3 demo.py --input samples/webhook.json
```

Show duplicate suppression. The second delivery produces no CRM attempt:

```bash
python3 demo.py --input samples/webhook.json --repeat 2
```

Show a retryable timeout followed by a successful dry run:

```bash
python3 demo.py --input samples/webhook.json --scenario transient-once
```

Show a bounded retry failure or a non-retryable mapping failure:

```bash
python3 demo.py --input samples/webhook.json --scenario transient-always
python3 demo.py --input samples/webhook.json --scenario permanent
```

The failure demonstrations intentionally return exit code `1`. Invalid input
returns `2`; a successful or duplicate-suppressed run returns `0`.

## Acceptance checks

Run the complete contract suite:

```bash
python3 -m unittest discover -s tests -v
```

The tests verify that:

- valid webhook data is normalized into the expected CRM structure;
- semantically equivalent payloads produce identical keys and fingerprints;
- exact redelivery is suppressed without a second CRM attempt;
- a reused event ID with changed data is classified as a non-retryable conflict;
- transient failures are visible and stop at the configured attempt ceiling;
- permanent failures stop after one attempt;
- invalid and timezone-naive inputs return structured validation errors;
- an injected environment secret is neither read nor rendered; and
- the demo completes under a Python audit hook that rejects socket events.

## Design decisions

- **Event identity and content are separate.** The idempotency key derives from
  the source event ID. A canonical fingerprint derives from normalized content.
  That lets the boundary distinguish an exact redelivery from a dangerous event
  ID reuse with changed content.
- **Only successful work is committed.** The in-memory ledger records an event
  after a simulated CRM success, so a failed attempt remains eligible for retry.
- **Retries are explicit and bounded.** Every attempt records its number, status,
  error code, and classification. Non-retryable failures do not loop.
- **The CRM adapter is a dry run by construction.** There is no HTTP client,
  credential lookup, SDK, or secret input in the implementation.

## Limitations and production changes

This is a reliability demonstration, not a production connector:

- The ledger lives only for one CLI run. Production needs a durable, atomic store
  with retention, concurrency control, and a defined replay policy.
- Failure scenarios are deterministic simulations. Production needs an inspected
  CRM API contract, authenticated least-privilege access, timeout policy,
  exponential backoff with jitter, rate-limit handling, and observability.
- Validation is intentionally narrow. It is not a complete email validator or a
  substitute for the source system's signed-webhook and schema requirements.
- The sample does not cover queues, multi-worker races, PII retention, regional
  compliance, monitoring, alerting, rollback, or operational ownership.
- A real implementation should define idempotency retention and decide how an
  operator resolves an event-ID/content conflict before any replay.

## Truthful portfolio wording

> **Independent technical work sample: webhook-to-CRM reliability boundary.**
> Built a standard-library Python dry run that validates and normalizes webhook
> data, generates deterministic idempotency evidence, suppresses duplicates,
> identifies event-ID conflicts, and exposes bounded retry/failure decisions.
> Includes an executable CLI and black-box tests. It does not connect to a real CRM
> and does not represent client work or a measured production outcome.
