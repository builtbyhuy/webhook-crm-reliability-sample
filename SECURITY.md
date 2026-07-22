# Security policy

## Scope

This repository is an offline technical sample, not a hosted service. Security
reports are still useful when they concern signature verification, secret
exposure, idempotency bypass, SQLite integrity, unsafe replay, or a network call
that contradicts the documented boundary.

Do not submit real webhook bodies, customer data, credentials, signing secrets,
or CRM tokens with a report. Reproduce with synthetic values.

## Reporting

Prefer the repository's private vulnerability-reporting channel when it is
available. If it is not available, contact the repository owner through the
public route listed on the owner profile before sharing sensitive details. Do
not paste a live secret into a public issue.

Include:

- the affected commit or version;
- a minimal synthetic reproduction;
- expected and observed behavior;
- whether output, SQLite, process arguments, or environment state exposed data;
  and
- a suggested mitigation if known.

## Secret handling

- `WEBHOOK_SIGNING_SECRET` is read from the process environment and used only to
  calculate the expected HMAC digest.
- The CLI signature argument and signing secret are never intentionally written
  to JSON output or SQLite.
- Audit metadata is recursively redacted by sensitive field name before storage.
- CLI arguments can be visible to other local processes on some operating
  systems. The argument interface is for a synthetic demonstration; a production
  adapter should receive the signature directly from the request header in
  memory.
- `.env` is ignored, and the repository does not auto-load it.

## Supported status

Only the current default branch is maintained. There is no production deployment
or security-service-level commitment for this sample.
