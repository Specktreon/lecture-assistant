# Runbook

For whoever runs the pilot. Commands assume the repository root and a filled `.env`.

## The pieces

| Process                   | Port        | What it does                                                                           | Health                          |
| ------------------------- | ----------- | -------------------------------------------------------------------------------------- | ------------------------------- |
| web (Next.js)             | 3000        | All screens                                                                            | page loads                      |
| api (FastAPI)             | 8000        | REST and student live stream (SSE)                                                     | `GET /healthz`                  |
| ingest                    | 8001        | Recorder WebSocket, live recognition and translation                                   | `GET /healthz`                  |
| worker (arq)              | —           | Final transcripts, translation, study materials, analytics (hourly), retention (04:27) | logs `worker.started`           |
| Postgres, Auth (Supabase) | 54321–54329 | Data and accounts                                                                      | `supabase status`               |
| Redis/Valkey              | 6379        | Live fan-out, queue, rate limits                                                       | `redis-cli ping`                |
| Ollama (optional)         | 11434       | Local translation and study-material models                                            | `curl localhost:11434/api/tags` |

Start everything with `make dev`; stop with `make stop`. Logs are JSON lines with
`request_id`, `user_id`, `lecture_id` and `job_id`; they never contain audio,
transcript text, names, emails or IPs.

## Before a lecture day

1. `make test` passes on the deployed revision; `make migrate` is at head.
2. The worker is running (`docker compose -f infra/docker-compose.yml ps`).
3. The recording phone is charged, on Wi-Fi, and the teacher has signed in once.
4. Enough disk for audio: about 115 MB per lecture hour (16 kHz PCM) in
   `AUDIO_STORE_DIR` (`recording-data` volume).

## During a lecture

| Symptom                                  | What happens and what to do                                                                                                       |
| ---------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| The phone loses the network              | Audio keeps recording into the browser's storage (IndexedDB) and is resent when the network returns. Keep the recorder page open. |
| The recorder page was closed or reloaded | Open the lecture's Record page again: it offers to continue the same recording. Audio not yet sent is still on the phone.         |
| Students see no live text                | Check ingest `/healthz` and Redis. Live text is optional: the full transcript is built after the lecture from the saved audio.    |
| Live translation is missing              | Check Ollama. Translation of the final transcript runs again after the lecture.                                                   |
| A student cannot open the lecture        | They must be enrolled (course join code) and signed in; the lecture link only works for members.                                  |

## After a lecture

- Ending the recording queues the final transcript automatically. Teachers see the
  status on the transcript page; a failed job shows **Transcribe again**.
- Run due jobs by hand: `uv --directory apps/api run python -m lecture_assistant.jobs`.
- Rebuild analytics: `uv --directory apps/api run python -m lecture_assistant.analytics --days 30`.
- Apply retention now: `uv --directory apps/api run python -m lecture_assistant.retention`.

## Backups and restore

- **Database.** Daily: `supabase db dump --data-only -f backup-$(date +%F).sql` (or
  `pg_dump` against `DATABASE_URL`); keep 14 days, encrypted, off the server. Restore
  into an empty database with `psql -f`, then `make migrate`.
- **Audio.** Copy `AUDIO_STORE_DIR` daily with the same retention. Audio older than the
  retention period is deleted on purpose and must not be restored.
- **Test a restore** once before the pilot starts and after any schema change.
- After restoring an older backup, run the retention command so deleted data does not
  come back.

## People and data requests

- **Access request.** The user downloads it under Settings → Your data. An admin never
  needs to export someone else's data by hand.
- **Erasure request.** The user deletes the account under Settings. If they cannot sign
  in, an admin disables the account, and the deletion is done by the operator in a
  database session (follow ADR 0029: events, then the `users` row, then the auth user).
- **Teacher leaves.** Revoke the teacher role under Admin → Users; their lectures and
  materials stay with the course.
- **Lost admin.** `make seed-admin EMAIL=...` creates another admin.

## Incidents

1. Note the time and the `request_id` from the error message or logs.
2. If personal data may have leaked, inform the university's data protection officer
   at once (GDPR: the authority must be told within 72 hours).
3. Admin → Audit log shows who changed users, roles, courses, enrollments,
   publication, transcripts and retention.
