# Production health alert drill

This packet records one controlled alert-and-response exercise for the public
`GET /api` health route. It is synthetic operational evidence, not a production
incident, customer-traffic sample, uptime measurement, or business outcome.

## Monitor contract

The `production-health` GitHub Actions workflow is registered on the default
branch. It checks the stable production route once daily at `15:10 UTC`, after
Vercel's `14:00-14:59 UTC` Hobby cron window. A healthy check requires both:

- HTTP status `200`; and
- the exact public JSON fields `service=webhook-reliability-boundary`,
  `status=ok`, `mode=dry-run`, and `version=1.0`.

The workflow records only the status, contract-match result, timestamp, source
commit, target, and run link in an alert issue. Actual failures are designed to
share one open issue title so subsequent checks update the same receipt.
Controlled drills use a run-specific title and cannot mask a real status or
contract failure.

## Observed healthy control

[Workflow run 30923699697](https://github.com/builtbyhuy/webhook-crm-reliability-sample/actions/runs/30923699697)
ran from exact default-branch commit
`52a6fdecbc09d4186fec46b169e38ada8b97d2e8` with
`controlled_failure=false`.

- Result: `success`.
- The live route returned HTTP `200` and matched the exact health contract.
- The alert and terminal-failure steps were skipped.
- No runtime-alert issue was created.

## Observed controlled alert

[Workflow run 30923741200](https://github.com/builtbyhuy/webhook-crm-reliability-sample/actions/runs/30923741200)
ran from the same commit with `controlled_failure=true`.

- The live route returned HTTP `200` and matched the exact health contract.
- The workflow classified the event as `controlled-drill` rather than an
  outage.
- `github-actions[bot]` created
  [issue #3](https://github.com/builtbyhuy/webhook-crm-reliability-sample/issues/3)
  with the exact run, commit, target, observation time, status, and contract
  result.
- The final step failed intentionally so GitHub kept the alert visible. The
  account owner received an unread `ci_activity` workflow-failure notification.

## Observed operator response

At `2026-08-04T15:23:21Z`, Codex rechecked the stable production route under
Huy's active goal authorization. It still returned HTTP `200` and matched the
exact public health contract.

The owner-authored
[triage comment](https://github.com/builtbyhuy/webhook-crm-reliability-sample/issues/3#issuecomment-5181120921)
records the receipt, controlled-drill classification, production recheck,
no-rollback decision, and limitations. Issue #3 was then closed as `completed`
at `2026-08-04T15:23:46Z`.

## What this proves

- a healthy production response can pass without creating an alert;
- a controlled failure can create a durable public issue through the workflow's
  scoped `issues: write` token;
- the workflow failure produces an owner-visible GitHub notification;
- an authorized operator can acknowledge, recheck, classify, and close the
  alert with an inspectable response record; and
- the drill is explicitly separated from a real outage claim.

## What remains unproved

The daily GitHub schedule is registered but has not yet been observed running
from the default branch. [GitHub documents scheduled workflows as
best-effort](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
This one drill does
not prove email delivery, real-outage detection, escalation, on-call response,
latency monitoring, uptime, an SLO, customer traffic, sustained operating
history, adoption, or revenue. Real-alert deduplication is statically reviewed
but will not be represented as runtime-proved until two genuine failures update
one open issue.

To remove this monitor, revert commit
`52a6fdecbc09d4186fec46b169e38ada8b97d2e8` and push the reviewed revert to the
default branch. No CRM data, queue, database, or customer system requires a
migration.
