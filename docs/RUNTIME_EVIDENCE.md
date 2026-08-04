# Runtime evidence

This packet separates a production runtime smoke from scheduled-operation,
customer-traffic, and reliability claims.

## Observed manual production smoke

At `2026-08-04T14:01:16.015Z`, the official Vercel CLI triggered the registered
`/api/monitor` cron route once. This was an operator-initiated synthetic check,
not the daily scheduler firing on its own.

The matching production log was retrieved after the trigger and contained the
following payload-free fields:

```json
{
  "deployment_commit": "71efbb2106a5d16394b741bd29a33fa5753a27d4",
  "deployment_id": "dpl_AXX8cgevzPmdksiHGNMk9KYzAAZv",
  "event_count": 0,
  "event_type": "runtime_heartbeat",
  "log_schema_version": "1.0",
  "method": "GET",
  "outcome": "heartbeat_ok",
  "request_id": "iad1::4mjvw-1785852076364-9c2478099a4d",
  "runtime_environment": "production",
  "runtime_region": "iad1",
  "service": "webhook-reliability-boundary",
  "service_version": "1.0",
  "status": 200
}
```

Vercel also bound the request to production deployment
`dpl_AXX8cgevzPmdksiHGNMk9KYzAAZv`, branch `main`, path `/api/monitor`, method
`GET`, and response status `200`. No webhook payload, contact data,
authorization value, signing secret, cron secret, or response body was present
in the application log.

The stable production alias `https://webhook-crm-reliability-sample.vercel.app`
resolved to that Ready deployment during verification.

## What this proves

- the deployed Python monitor function executed in Vercel production;
- the configured bearer authentication path accepted Vercel's invocation;
- the function returned HTTP 200 and emitted the expected structured log;
- the log was bound to the recorded deployment, commit, environment, region,
  and request ID; and
- the heartbeat performed no CRM call, outbound network request, or persistent
  write.

## What remains unproved

This check was triggered manually. It does not prove that the daily scheduler
fired autonomously, and it is not customer traffic, sustained availability,
latency monitoring, alert delivery, incident response, an SLO, adoption, or a
business outcome. A scheduler claim requires a separately observed invocation
that was not initiated with `vercel crons run`.

The underlying Vercel runtime logs are private to the project owner. This file
is a sanitized, self-published evidence packet, not independent third-party
attestation.
