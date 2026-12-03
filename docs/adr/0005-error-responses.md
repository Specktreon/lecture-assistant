# 0005. Error responses use RFC 9457 problem details

- Status: accepted
- Date: 2026-12-03

## Context

The web client and future integrations need one predictable error shape. Errors must not leak
internals or echo personal data from requests.

## Decision

- All API errors are `application/problem+json` (RFC 9457): `type`, `title`, `status`, optional
  `detail`, plus `request_id`, and `errors` for validation failures.
- Our own error types use `urn:lecture-assistant:problem:<code>` as `type`; generic HTTP errors use
  `about:blank`.
- Domain code raises `AppError` subclasses (`NotFoundError`, more as needed). Handlers convert
  them, Starlette HTTP errors and validation errors.
- Validation issues keep only `loc`, `msg` and `type`; the offending `input` is dropped.
- Unhandled exceptions become a generic 500 inside `RequestContextMiddleware`, so the request id is
  still in context; the exception is logged with its traceback, never returned.

## Consequences

The client can treat every non-2xx body the same way. Course-scoped 404s (blueprint rule 4) will
use `NotFoundError` so they are indistinguishable from real absence.
