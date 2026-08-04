# Architecture

## Boundaries

The local CLI begins with raw bytes already saved to a file and ends with a
simulated CRM decision. It never creates a socket and never performs a real CRM
write. The preview API adds an HTTPS ingress adapter but still performs no
outbound request or CRM write.

```text
demo.py
  read exact bytes
  authenticate HMAC-SHA256
  parse JSON
      |
      v
reliability.py
  normalize_event
  deterministic key + fingerprint
      |
      v
SQLiteLedger (BEGIN IMMEDIATE)
  claim / duplicate / conflict / replay decision
  simulated CRM attempts
  terminal state + redacted audit rows

api/index.py
  receive HTTPS request through Vercel
  bound body read + collect request metadata
      |
      v
web_api.py
  content-type, query, body, and batch limits
  authenticate HMAC-SHA256 before JSON parsing
  request-scoped in-memory SQLite processing
  security headers + safe structured response and log

Vercel Cron (daily UTC schedule)
  Authorization: Bearer CRON_SECRET
      |
      v
api/monitor.py -> web_api.handle_monitor_request
  constant-time authorization comparison
  zero outbound network calls + zero persistent writes
  deployment/commit/environment/region-bound payload-free heartbeat log
```

## Component responsibilities

### CLI boundary (`demo.py`)

- Reads the file once as bytes.
- Retrieves `WEBHOOK_SIGNING_SECRET` from the environment.
- Rejects authentication before parsing untrusted JSON.
- Opens an in-memory or file-backed ledger.
- Emits sorted structured JSON and meaningful exit codes.

### Reliability core (`reliability.py`)

- `verify_webhook_signature` validates the `sha256=<hex>` envelope and compares
  equal-length hex digests with `hmac.compare_digest`.
- `normalize_event` validates required fields and derives a stable CRM payload,
  idempotency key, and content fingerprint.
- Retry helpers calculate evidence only. No timer or sleep function is called.
- `process_event` owns the event-state transition and simulated adapter outcome.

### Preview API boundary (`web_api.py`, `api/index.py`)

- `api/index.py` translates the platform request into a small testable contract.
- `web_api.py` rejects unsupported methods and media types, limits raw bodies to
  64 KiB and event batches to 10, and validates bounded simulation parameters.
- The raw body is authenticated before JSON parsing. The signing secret comes
  from the platform environment and never enters response or application logs.
- Request logs contain method, status, duration, request ID, event count, and an
  aggregate outcome. They omit headers, body content, contact data, and digests.
- The adapter suppresses the base HTTP server's client-address log so the
  application emits only its payload-free JSON record.
- The API ledger is intentionally in-memory and request-scoped. It can show two
  identical events in one signed batch being deduplicated; it cannot claim
  duplicate suppression across serverless invocations.

### Runtime heartbeat boundary (`api/monitor.py`, `vercel.json`)

- Vercel invokes `/api/monitor` once daily through the production deployment.
- `CRON_SECRET` is supplied by the platform as a bearer token and compared in
  constant time. Missing configuration fails closed with 503; an invalid token
  returns 401.
- The route performs no outbound request and no persistent write. It returns and
  logs only the service/version, sanitized platform environment, region,
  deployment ID, commit, request ID, duration, status, and heartbeat outcome.
- This provides a synthetic runtime trace only after an invocation is observed
  in platform logs. Source, configuration, or a Ready build alone is not runtime
  evidence and the heartbeat is not customer traffic or an availability SLO.

### SQLite ledger

`event_ledger` stores the latest terminal state per deterministic key:

- payload fingerprint;
- `processing`, `succeeded`, `retry_exhausted`, or `permanent_failed` state;
- explicit replay count; and
- cumulative simulated attempt count.

`audit_log` is append-only through the public ledger API. It stores the action,
key, and redacted JSON details. It deliberately omits raw payloads, contacts,
secrets, and supplied signatures.

## Atomicity decision

Each demo event runs inside `BEGIN IMMEDIATE`. The event decision, attempt audit,
and terminal state commit together. An exception rolls back the whole event. A
second local process waits for the SQLite write lock, then observes the committed
state and suppresses or rejects work accordingly.

Holding a write transaction while calling a real remote CRM would be a poor
production design. The sample has no remote call; a production implementation
should use a queue/outbox, compare-and-set claim, lease, and short database
transactions. That gap is explicit rather than hidden.

## Data minimization

The event row contains hashes and counters, not the normalized CRM payload. Audit
details include attempt classification and retry numbers but not contact data.
Recursive key-based redaction is defense in depth, not a substitute for avoiding
sensitive audit inputs.
