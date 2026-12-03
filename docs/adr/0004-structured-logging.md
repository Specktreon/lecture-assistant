# 0004. Structured logging and the no-personal-data rule

- Status: accepted
- Date: 2026-12-03

## Context

Blueprint rule: never log audio, transcript text or personal data; logs are structured JSON with
`request_id`, `user_id`, `lecture_id` and `job_id` where relevant.

## Decision

- Standard library `logging` with a small `JsonFormatter` (`core/logging.py`): one JSON object per
  line on stdout. No extra logging dependency.
- Correlation fields come from context variables (`request_id_var`, `user_id_var`,
  `lecture_id_var`, `job_id_var`), so call sites do not pass them. Extra fields go through
  `extra={...}` and must be identifiers or counts only.
- `user_id` (a pseudonymous UUID) is allowed. Email, name, IP address, audio and transcript text
  are never logged.
- uvicorn's access log is disabled: it records client IPs and full query strings (which will carry
  recorder tickets). `RequestContextMiddleware` logs method, path (no query string), status and
  duration instead.
- `X-Request-ID`: a well-formed incoming value (8–64 chars of `[A-Za-z0-9._-]`) is kept, otherwise
  a new one is generated; it is echoed in the response and in every error body.

## Consequences

Log lines are greppable by request, lecture and job. Reviewers must check new `extra=` fields
against the rule; a test guards the request log against query strings and IPs.
