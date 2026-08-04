# Production gaps

This repository includes a deployable dry-run ingress, but it is not a production
webhook-to-CRM service. A real integration needs the following work after
inspecting the actual source and CRM contracts.

## Ingress and authenticity

- Replace the preview ingress with an approved hardened gateway and documented
  ownership, abuse controls, and availability target.
- Match the provider's exact signature header, canonicalization, timestamp, and
  secret-rotation rules.
- Enforce freshness to reduce signed-payload replay; event idempotency alone is
  not a timestamp policy.
- Bound body size and parsing resources before accepting untrusted input.
- Retrieve versioned secrets from an approved secret manager, not a developer
  shell variable.

## Delivery architecture

- Persist accepted events to a queue or transactional outbox before remote work.
- Use short compare-and-set transactions, worker leases, and lease expiry instead
  of holding a SQLite write transaction across network I/O.
- Define crash recovery for a remote success followed by a local commit failure.
- Use the CRM's native idempotency mechanism when available.
- Decide ordering, concurrency, dead-letter, replay-approval, and poison-event
  policies with an accountable operator.

## HTTP behavior

- Use a supported HTTP client with connection, TLS, DNS, and timeout policy.
- Parse numeric and HTTP-date `Retry-After` forms according to the actual API.
- Add bounded jitter to prevent synchronized retries.
- Classify provider-specific 4xx/5xx bodies and retry only documented cases.
- Execute delays through a queue scheduler or controlled worker; this sample only
  records them.

## Data and storage

- Choose a store suitable for the required worker count and availability target.
- Encrypt data in transit and at rest, restrict access, and back up/restore test.
- Define idempotency and audit retention, deletion, legal basis, data residency,
  and subject-request handling.
- Avoid storing contact payloads unless the delivery design requires it; tokenize
  or encrypt sensitive fields when retention is necessary.
- Add schema migrations and forward/backward compatibility policy.

## Operations

- The preview has payload-free structured request logs and a once-daily,
  side-effect-free synthetic heartbeat. Extend these with reviewed metrics,
  traces, alerts, and queue-depth signals without exposing payloads or secrets.
- A successful heartbeat is not an uptime measurement, user-traffic sample,
  incident response, or SLO. Define monitoring frequency, error budget, alert
  ownership, escalation, and evidence retention with the receiving owner.
- One controlled GitHub issue drill proves only that the synthetic alert and
  response path executed once. It does not establish real-incident detection,
  email delivery, escalation, on-call coverage, or sustained operation.
- Define service ownership, on-call response, replay approval, incident handling,
  reconciliation, and rollback.
- Load-test expected bursts and failure storms.
- Run provider sandbox, contract, integration, and fault-injection tests.
- Perform a threat model and security review against the deployed architecture.

## Product and commercial truth

No real buyer requirements, production traffic, CRM account, delivery outcome, or
payment is represented here. Those must be established separately before this
sample can inform a scoped paid implementation.
