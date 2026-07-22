# Demo script

These commands run entirely on local synthetic data. Start from the repository
root. The secret and signature are public demo fixtures, not credentials.

## 120-second recording cut

### 0:00–0:15 — Business problem

State that connecting two APIs is easy compared with preventing duplicate side
effects, bounding transient failures, and leaving a recoverable audit trail.

### 0:15–0:30 — Architecture in one view

Show the README flow: raw body/signature → validation → deterministic identity →
atomic SQLite claim → simulated CRM retry decision → audit/replay state.

### 0:30–0:55 — Happy path and duplicate safety

Run the same signed event twice against one temporary ledger. Show `would_write`
followed by `duplicate_suppressed` from a separate process.

### 0:55–1:20 — Failure and recovery

Run `transient-always` with two attempts, show durable `retry_exhausted`, then
use `--replay-exhausted` to demonstrate explicit operator authorization. Mention
the deterministic 429 case and recorded `Retry-After` evidence.

### 1:20–1:40 — Verification

Run `python3 -m unittest discover -s tests -v`. Point out signature, conflict,
500/429, restart, replay, redaction, SQLite-integrity, and no-socket tests.

### 1:40–1:52 — Limitations

State that the CRM, HTTP responses, and data are simulated; there is no queue,
provider API, distributed lease, monitoring system, or production result.

### 1:52–2:00 — Offer and CTA

Offer a bounded Integration Reliability Audit and ask for one sanitized event
contract plus one observed failure mode.

## Command reference

## 1. Set the fixture values

```bash
export WEBHOOK_SIGNING_SECRET='demo-only-secret'
export DEMO_SIGNATURE='sha256=55f6559c5de036ead57e1147e6c40cf5b04b16b26add32dd3a867a380e17ad6d'
export DEMO_STATE_DIR="$(mktemp -d)"
```

The signature covers the exact checked-in bytes of `samples/webhook.json`. Editing
the file correctly makes the signature invalid.

## 2. Authenticate and normalize

```bash
python3 demo.py \
  --input samples/webhook.json \
  --signature "$DEMO_SIGNATURE"
```

Expected: exit `0`, `authentication.verified=true`, one `would_write` run, no
network call, no executed delay, and a redacted signature.

## 3. Prove restart-safe duplicate suppression

```bash
python3 demo.py \
  --input samples/webhook.json \
  --signature "$DEMO_SIGNATURE" \
  --ledger "$DEMO_STATE_DIR/duplicate.sqlite3"

python3 demo.py \
  --input samples/webhook.json \
  --signature "$DEMO_SIGNATURE" \
  --ledger "$DEMO_STATE_DIR/duplicate.sqlite3"
```

Expected: first run `would_write`; second run `duplicate_suppressed` with an empty
attempt list. The second process reads the durable first-process state.

## 4. Inspect HTTP 500 and 429 decisions

```bash
python3 demo.py \
  --input samples/webhook.json \
  --signature "$DEMO_SIGNATURE" \
  --scenario transient-500-once

python3 demo.py \
  --input samples/webhook.json \
  --signature "$DEMO_SIGNATURE" \
  --scenario rate-limit-once
```

Expected: each exits `0` after two simulated attempts. The first records a
one-second exponential backoff. The second records one-second backoff evidence,
`retry_after_seconds=4`, and a selected four-second delay. Neither command sleeps.

## 5. Prove bounded exhaustion and explicit replay

The first two commands intentionally exit `1`.

```bash
python3 demo.py \
  --input samples/webhook.json \
  --signature "$DEMO_SIGNATURE" \
  --scenario transient-always \
  --max-attempts 2 \
  --ledger "$DEMO_STATE_DIR/replay.sqlite3"

python3 demo.py \
  --input samples/webhook.json \
  --signature "$DEMO_SIGNATURE" \
  --ledger "$DEMO_STATE_DIR/replay.sqlite3"

python3 demo.py \
  --input samples/webhook.json \
  --signature "$DEMO_SIGNATURE" \
  --replay-exhausted \
  --ledger "$DEMO_STATE_DIR/replay.sqlite3"
```

Expected: two failed attempts and `retry_exhausted`; then zero attempts with
`explicit_replay_required`; then one authorized replay and `would_write`.

## 6. Prove invalid authentication stops before processing

This command intentionally exits `2`.

```bash
python3 demo.py \
  --input samples/webhook.json \
  --signature 'sha256=0000000000000000000000000000000000000000000000000000000000000000'
```

Expected: `invalid_signature` and no `runs` field.

## 7. Run the contract suite

```bash
python3 -m unittest discover -s tests -v
```

The temporary directory can be discarded after the walkthrough. It contains
only synthetic SQLite state.
