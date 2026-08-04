# Architecture

## Boundary

The executable boundary begins with raw bytes already saved to a local file and
ends with a simulated CRM decision. It never creates a socket and never performs
a real write.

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
