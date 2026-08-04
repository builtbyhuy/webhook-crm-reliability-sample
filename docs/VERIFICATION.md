# Verification

## Automated contract

```bash
python3 -m unittest discover -s tests -v
```

The suite exercises the CLI in subprocesses so argument parsing, environment
handling, raw-body authentication, JSON output, exit codes, and file-backed
restart behavior are covered together. Focused direct checks cover audit
redaction and SQLite integrity.

Covered contracts:

- valid, invalid, and missing HMAC signatures;
- normalized synthetic CRM payload and deterministic hashes;
- same-process and cross-process duplicate suppression;
- same event ID with changed normalized content;
- HTTP 500 then success;
- HTTP 429 with deterministic `Retry-After` then success;
- non-retryable mapping failure;
- bounded retry exhaustion;
- blocked replay without operator authorization;
- successful explicit replay and subsequent duplicate suppression;
- cumulative attempts and replay count after restart;
- recursive audit redaction;
- absence of supplied secret and signature bytes in output and SQLite;
- `PRAGMA integrity_check` on the durable ledger; and
- successful execution under an audit hook that raises on Python socket events.

## Syntax compilation

```bash
python3 -m compileall -q demo.py reliability.py tests
```

This detects syntax/import compilation failures. It does not replace behavioral
tests.

## Manual deterministic demos

Follow `docs/DEMO_SCRIPT.md`. Use a distinct ledger path for each scenario so a
prior successful event does not correctly suppress the next scenario.

## What these checks do not prove

- They do not authenticate a remote webhook source.
- They do not call or validate a CRM API.
- They do not measure uptime, latency, delivery rate, or business impact.
- The socket audit hook covers Python-level socket audit events during the CLI
  run; it is not an operating-system packet capture.
- SQLite integrity confirms the local file structure, not distributed-database
  behavior.
- Tests do not prove compliance with a provider-specific signature, retry, PII,
  or retention contract.

CI runs the same compile and unittest commands on pinned Python patch releases,
with no package-install step.
