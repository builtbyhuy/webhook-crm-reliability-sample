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

## Observed second scheduled-window production heartbeat

At `2026-08-04T14:52:49.136Z`, a second authenticated production invocation
appeared without another operator trigger from this audit. It was distinct from
the manual smoke by timestamp and request ID while remaining bound to the same
production deployment and commit:

```json
{
  "deployment_commit": "71efbb2106a5d16394b741bd29a33fa5753a27d4",
  "deployment_id": "dpl_AXX8cgevzPmdksiHGNMk9KYzAAZv",
  "event_count": 0,
  "event_type": "runtime_heartbeat",
  "log_schema_version": "1.0",
  "method": "GET",
  "outcome": "heartbeat_ok",
  "request_id": "iad1::4fp2d-1785855169136-7c3d44b86888",
  "runtime_environment": "production",
  "runtime_region": "iad1",
  "service": "webhook-reliability-boundary",
  "service_version": "1.0",
  "status": 200
}
```

The production deployment registered `/api/monitor` at `0 14 * * *`, its
encrypted `CRON_SECRET` was present, and the route rejected requests without
the matching bearer value. Vercel documents that Hobby cron jobs may run at any
point during the configured hour and that it injects `CRON_SECRET` as the
`Authorization` bearer value when invoking a cron route:
<https://vercel.com/docs/cron-jobs/manage-cron-jobs>.

**Attribution status:** the observed timing, authentication, configuration, and
absence of a second operator trigger support the inference that Vercel's daily
scheduler produced this event. The runtime log does not expose a cryptographic
caller identity or the authorization header, so this packet records scheduler
attribution as a bounded inference, not direct caller proof.

## What this proves

- the deployed Python monitor function executed in Vercel production;
- the configured bearer authentication path accepted Vercel's invocation;
- the function returned HTTP 200 and emitted the expected structured log;
- the log was bound to the recorded deployment, commit, environment, region,
  and request ID; and
- a separate authenticated production heartbeat occurred inside the registered
  daily schedule window without another operator trigger from this audit; and
- the heartbeat performed no CRM call, outbound network request, or persistent
  write.

## What remains unproved

The second event supports scheduler attribution but does not cryptographically
prove the caller. Two successful synthetic invocations on one day are not
customer traffic, sustained availability, latency monitoring, alert delivery,
incident response, an SLO, adoption, or a business outcome.

The underlying Vercel runtime logs are private to the project owner. This file
is a sanitized, self-published evidence packet, not independent third-party
attestation.
