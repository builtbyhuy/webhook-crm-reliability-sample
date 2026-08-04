# Verification

## Automated contract

```bash
python3 -m unittest discover -s tests -v
```

The suite exercises the CLI in subprocesses so argument parsing, environment
handling, raw-body authentication, JSON output, exit codes, and file-backed
restart behavior are covered together. Focused direct checks cover audit
redaction, SQLite integrity, and the preview API's request/response boundary.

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

Preview API contracts additionally cover:

- public health response with no secret dependency;
- JSON-only POST ingress and 64 KiB raw-body limit;
- HMAC rejection before JSON parsing or processing;
- bounded scenario, retry-attempt, and event-batch inputs;
- safe validation, authentication, method, and internal-error responses;
- request-scoped duplicate suppression;
- explicit disclosure of request-scoped, non-durable SQLite state;
- no-store and API hardening headers; and
- structured logs without headers, payloads, contact data, or secret material.

Runtime-monitor contracts additionally cover:

- missing `CRON_SECRET` failing closed;
- invalid bearer authorization and unsupported methods;
- a valid side-effect-free heartbeat;
- safe deployment ID, commit, environment, and region binding;
- rejection of log-injection-shaped platform values;
- request-ID sanitization; and
- a once-daily `/api/monitor` Vercel Cron configuration.

## Syntax compilation

```bash
python3 -m compileall -q api web_api.py demo.py reliability.py tests
```

This detects syntax/import compilation failures. It does not replace behavioral
tests.

## Manual deterministic demos

Follow `docs/DEMO_SCRIPT.md`. Use a distinct ledger path for each scenario so a
prior successful event does not correctly suppress the next scenario.

## Reviewer reproduction and handoff

1. Record the reviewed commit with `git rev-parse HEAD` and confirm the worktree
   is clean with `git status --short`.
2. Use Python 3.11 or later and run the automated contract plus syntax commands
   above. The expected result is 42 passing tests and no compile error.
3. Run the four deterministic CLI cases in `docs/DEMO_SCRIPT.md`: success,
   duplicate suppression, retry exhaustion, and explicit replay. Confirm the
   documented exit codes and inspect the sanitized audit rows.
4. Start the standard-library handler locally with a disposable signing secret,
   then verify `GET /api`, a rejected signature, and one correctly signed
   synthetic event. Never use production payloads or credentials.
5. For a deployed preview, inspect the exact deployment commit and build result.
   For runtime evidence, wait for Vercel—not the reviewer—to invoke the secured
   daily `/api/monitor` cron, then inspect recent production logs for the
   `runtime_heartbeat` event and match its deployment ID, commit, request ID,
   status, and environment. A successful build or registered cron alone is not
   runtime proof. The operator-triggered smoke and distinct scheduled-window
   event are recorded with attribution limits in `docs/RUNTIME_EVIDENCE.md`.
6. For alert-path evidence, run one healthy control and one explicitly labeled
   controlled failure from the default branch. Verify the healthy run creates no
   issue, the drill creates a run-bound issue, GitHub surfaces a workflow-failure
   notification, and an authorized operator rechecks production before closing
   the issue. The observed packet is `docs/ALERT_DRILL.md`.
7. If the main webhook route is invoked separately, bind its response request ID
   to the matching payload-free `webhook_request` log. Do not use production
   payloads or credentials for a portfolio check.
8. Deliver the commit ID, commands, outputs, sanitized ledger or response,
   observed request ID, limitations, and rollback instruction to the receiving
   owner.

The receiving owner still decides the provider signature/timestamp contract,
CRM idempotency semantics, persistence and queue design, retention, alerting,
replay authority, SLO, and rollback window. To roll back this sample, revert the
single published change and redeploy; no external CRM data migration exists.

## What these checks do not prove

- Local tests do not authenticate a remote webhook source. A preview invocation
  proves only the sample's HMAC boundary with a synthetic request.
- They do not call or validate a CRM API.
- They do not measure uptime, latency, delivery rate, or business impact.
- The socket audit hook covers Python-level socket audit events during the CLI
  run; it is not an operating-system packet capture.
- SQLite integrity confirms the local file structure, not distributed-database
  behavior.
- Tests do not prove compliance with a provider-specific signature, retry, PII,
  or retention contract.
- A preview deployment does not prove durable cross-request idempotency,
  production monitoring, an alert response, or a service-level objective.
- A scheduled heartbeat proves only that Vercel invoked one deployed function
  at one point in time. It does not prove customer traffic, sustained
  availability, incident handling, or business impact.
- A controlled alert issue and response prove one synthetic alert path. They do
  not prove a real incident, on-call performance, uptime, or an SLO.

CI runs the same compile and unittest commands on pinned Python patch releases,
with no package-install step.
