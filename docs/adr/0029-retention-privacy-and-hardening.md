# 0029. Retention, GDPR rights, course analytics and hardening

- Status: accepted
- Date: 2026-12-09

## Context

Blueprint P8 asks for a security review, retention jobs, export and deletion, an
accessibility audit, a runbook and pilot onboarding. ADR 0028 deferred teacher course
analytics (with a minimum group size) and raw-event retention to this milestone.

## Decision

### Retention

- The periods live in `system_settings` under `retention`:
  `{audio_days: 90, events_months: 13}` by default (blueprint section 17). Admins
  change them on the settings page; every change is audited.
- Audio (master WAV and its chunks, one folder per recording session) is deleted
  `audio_days` after the transcript was published, or after the recording ended if it
  was never published. Audio that a pending or running transcription job still needs
  is kept. The `recordings` row stays, marked `deleted_at`, so transcripts and
  citations keep working; reprocessing then answers `audio-deleted`.
- Teachers can delete a lecture's audio at once (`DELETE /lectures/{id}/audio`),
  except while it is still being recorded or transcribed.
- Raw analytics events and app sessions older than `events_months` are deleted.
  Rollups hold no personal data and are kept (blueprint section 11).
- The worker runs the rules every night (04:27); `python -m lecture_assistant.retention`
  runs them now. Each deleted recording writes an audit row (actor null, reason).

### Export and erasure

- `GET /me/export` returns, as a JSON download, the profile and roles, course
  enrollments and teaching assignments, app sessions, analytics events and flashcard
  ratings. It replaces `/me/activity/export`.
- `DELETE /me` needs the current password (checked against the auth provider, rate
  limited). The last active admin cannot delete themselves. In one transaction it
  writes a pseudonymous `user.deleted` audit row, deletes the user's analytics events
  and `users` row (enrollments, roles, sessions and ratings cascade; content written as
  staff stays with its course, author set to null), then deletes the auth account. If
  the auth call fails, nothing is deleted.
- `audit_log.actor_id` no longer has a foreign key (migration 0008): the log is
  append-only, so erasing a user must not rewrite it. The id that remains is a random
  UUID with nothing left to link it to.
- A token issued before the deletion cannot recreate the profile: provisioning checks
  for a `user.deleted` audit row first.

### Course analytics for teachers

- `GET /courses/{id}/analytics?days=` (course staff and admins) reads only rollups.
- Minimum group of 5: a course with fewer than 5 active enrollments shows no student
  figures; a lecture shows them only if, on some day, at least 5 people were counted
  in one of its daily distinct counts (active users, live viewers or reviewing
  students). The teacher's own figure (time to publish) is always shown.

### Hardening

- The API adds `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, a
  deny-all CSP and `Cache-Control: no-store` unless an endpoint sets its own; HSTS in
  production.
- The web app sends a per-request nonce CSP from `src/proxy.ts`
  (`script-src 'self' 'nonce-…' 'strict-dynamic'`, connections only to the API and the
  ingest) plus `nosniff`, `DENY` framing, a strict referrer policy, a permissions
  policy that allows only the microphone, and HSTS in production. Tokens live in
  localStorage (ADR 0012), so blocking injected scripts matters more than static
  rendering; every page renders per request.
- An automated accessibility spec (`e2e/accessibility.spec.ts`) checks the main
  screens on every CI run. A menu button now shows the navigation on narrow screens.

## Consequences

- Deleting audio is irreversible: retranscription and audio playback stop for that
  lecture. Teachers see the date on the transcript page.
- Retention deletes rows from the partitioned events table; dropping whole monthly
  partitions would be cheaper at scale and can replace it later.
- The role cache (60 s) can keep a deleted user's principal briefly in other API
  processes; their requests then fail and the token expires soon after.
