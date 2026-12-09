# 0020. Processing jobs in a Postgres table, run by the arq worker

- Status: accepted
- Date: 2026-12-08

## Context

Milestone G (blueprint P4) needs background work after a recording ends: assemble the
audio, run batch speech recognition and store the final transcript. The work can take as
long as the lecture. It must never be lost when a process restarts, never run twice at
once for one lecture, and failures must be visible to staff and retryable. arq (already
in the stack) keeps jobs in Redis, which is not the durable store and cannot join the
transaction that ends a recording.

## Decision

- Jobs are rows of `processing_jobs` (lecture, kind, status, attempts, last_error,
  run_after, timestamps). A job is enqueued **in the same transaction** as the event
  that causes it: the ingest `_finish` that ends a recording session, or the
  `reprocess` endpoint. A rolled-back stop never leaves a job; a committed one always does.
- A partial unique index allows one _pending_ job per lecture and kind; a second
  request joins the first (`ON CONFLICT DO NOTHING`).
- The worker polls every `JOBS_POLL_SECONDS` with an arq cron (`unique`, timeout
  `JOBS_STALE_SECONDS`). It claims one due row at a time with
  `SELECT … FOR UPDATE SKIP LOCKED`, so several workers can run safely.
- A pending job waits while a fresh running job of the same lecture and kind exists.
  A running job older than `JOBS_STALE_SECONDS` (its worker died) is claimed again.
- While a recording of the lecture is still open, the job is deferred by 60 s without
  counting an attempt.
- Failures retry with exponential backoff (30 s, 60 s, …) up to `JOBS_MAX_ATTEMPTS`,
  then the job is `failed`. `last_error` stores only the exception type, never
  transcript text or personal data. Staff see the latest job's status on the review
  screen and can request a new run.
- `python -m lecture_assistant.jobs` runs every due job once and exits, for operators
  and the end-to-end tests.

## Consequences

- No new service or dependency. Polling adds at most `JOBS_POLL_SECONDS` of latency,
  negligible next to transcription time.
- Later milestones (translation, study materials) add a `kind` and a handler; the
  queue, retries and status display are shared.
