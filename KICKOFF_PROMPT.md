# Project: AI Lecture Assistant — kickoff for Claude Code

You are the lead engineer on a new web application: an AI-powered lecture assistant for international university students in France. A teacher's lecture is recorded on an iPhone, transcribed live, translated live into each student's chosen language, and turned after the lecture into a corrected transcript, structured notes, a summary and flashcards that the teacher reviews and publishes.

The architecture is already designed and approved. The full blueprint is in `docs/blueprint.md` (exported from our design doc). Read it completely before doing anything else. It is the source of truth; if this prompt and the blueprint disagree, the blueprint wins, and you tell me about the conflict.

## How we will work

- Work in the milestones below, in order. Stop at the end of each milestone, summarize what you built, how to run it, what you tested, and any decision you had to make. Wait for my approval before starting the next milestone.
- Before writing code for a milestone, show me a short plan (files to create, libraries to add, open questions). Wait for my go-ahead.
- Build only what the current milestone asks for. Do not scaffold future features "while you are there".
- Ask before adding any dependency or service that is not in the stack below.
- Every feature ships with tests. A milestone is done only when lint, type-check and tests pass locally and in CI.
- Record every non-trivial technical decision as a short ADR in `docs/adr/NNNN-title.md`.
- Never commit secrets. Every config value comes from environment variables, documented in `.env.example`.

## Fixed technology stack (do not change without asking)

- Frontend: Next.js (App Router) + React + TypeScript (strict), Tailwind CSS, shadcn/ui (Radix), TanStack Query, next-intl (EN and FR interface), TipTap later for rich text.
- API client: generated from the FastAPI OpenAPI schema (openapi-typescript + openapi-fetch) into `packages/api-client`. No hand-written fetch calls to our API.
- Backend: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async) + Alembic, arq for jobs. One codebase, three process entrypoints: `api` (REST + SSE), `ingest` (recorder WebSocket + ASR streams), `worker` (arq jobs). Modular monolith, no microservices.
- Data: PostgreSQL 16 via Supabase (local: Supabase CLI stack), Supabase Auth (email + password, verification, reset, invite), Supabase Storage (private buckets, signed URLs). Redis for Redis Streams (live event log), pub/sub fan-out and the arq queue.
- Migrations: Alembic owns our `public` schema. Supabase owns the `auth` schema; never write migrations against it.
- Tooling: pnpm workspaces for JS, uv for Python, ruff + mypy (strict on our package), pytest + httpx + pytest-asyncio, ESLint + Prettier, Vitest + Testing Library, Playwright (Chromium and WebKit), pre-commit hooks, GitHub Actions CI.
- Local dev: `docker compose` for Redis and the three backend processes, `supabase start` for Postgres/Auth/Storage, Next.js dev server. One `make dev` command starts everything.

## Repository layout

```
/
  apps/web/                      Next.js app (all roles, one app)
  apps/api/                      FastAPI project
    src/lecture_assistant/
      core/                      config, db, security, logging, errors
      auth/                      JWT verification, current user, roles
      policy/                    can(user, action, resource) — the only place authorization rules live
      audit/                     audit_log writer
      analytics/                 event registry (Pydantic schema per event), intake, sessions
      courses/ lectures/ live/ transcripts/ materials/ admin/
      ai/                        adapter interfaces + implementations + fakes
      entrypoints/               api.py, ingest.py, worker.py
    migrations/                  Alembic
    tests/
  packages/api-client/           generated TypeScript client
  spikes/recorder/               Milestone B
  spikes/asr-bakeoff/            Milestone B
  infra/                         docker-compose.yml, CI helpers
  docs/blueprint.md  docs/adr/
  CLAUDE.md  Makefile  .env.example
```

## Non-negotiable rules from the blueprint

1. Roles live in the `user_roles` table and are read by the API on each request (cache 60 s). Never trust roles from token claims or `user_metadata`. Only admin endpoints can change roles; every change is audited.
2. A user can have several roles (student, teacher, admin). Teachers and admins cannot self-register: teachers are invited by an admin; admins are created by an admin; the first admin is created by `make seed-admin EMAIL=...`.
3. The browser never queries Postgres directly. All data goes through FastAPI. Enable RLS with deny-all for Supabase's public client roles as defense in depth.
4. Authorization is deny-by-default and lives only in `policy/`. Course-scoped resources return 404 (not 403) to users outside the course.
5. Privileged writes (users, roles, courses, enrollments, publication, transcript edits) write an `audit_log` row in the same transaction.
6. Analytics events are validated against a per-event Pydantic schema; unknown properties are dropped; never store transcript text or other free text in events. Store no IP addresses in analytics.
7. Every AI capability sits behind an interface in `ai/`: `StreamingASR`, `BatchASR`, `Translator`, `LLMClient`. Each has a fake implementation (`ReplayASR` replays a WAV file with a reference transcript; fake translator/LLM return deterministic output) so all tests and local development run without API keys.
8. Never log audio, transcript text or personal data. Logs are structured JSON with request_id, user_id, lecture_id and job_id where relevant.
9. Accessibility target is WCAG 2.2 AA from the first screen: keyboard navigation, visible focus, 4.5:1 contrast, light and dark themes.

## Milestone A — Repository foundation and project memory

1. Create the repository layout above, tooling configs, pre-commit, Makefile (`dev`, `test`, `lint`, `typecheck`, `migrate`, `gen-client`, `seed-admin`) and a GitHub Actions workflow running lint, type-check and tests for both apps.
2. Write `CLAUDE.md` for future sessions: project summary (5 lines), stack, layout, commands, the non-negotiable rules above, testing expectations, and "read docs/blueprint.md before changing architecture".
3. Minimal FastAPI app with `/healthz`, config loading, structured logging and error handling; minimal Next.js app shell with the design tokens, light/dark theme and an empty role-aware sidebar.
4. OpenAPI client generation wired end to end (`make gen-client`), with one typed call from the web app to `/healthz`.

Done when: a fresh clone runs `make dev` and `make test` successfully, and CI is green.

## Milestone B — Risk spikes (Phase 0, code part)

1. `spikes/recorder`: a single mobile web page (served over HTTPS on the local network, e.g. via a dev tunnel) that captures the microphone with an AudioWorklet, resamples to 16 kHz mono PCM16, sends 100 ms frames with a 4-byte sequence number over a WebSocket to a tiny FastAPI endpoint, keeps unacknowledged frames in IndexedDB, resends after reconnect, uses the Screen Wake Lock API, and logs `visibilitychange`, track `mute`/`ended` events and every gap with timestamps. The server writes the audio to WAV files and a JSON gap report. Include a test checklist in `spikes/recorder/README.md` for a 2-hour run on a real iPhone: screen on, screen locked, app switch, incoming call, Control Center, Wi-Fi to 4G handover, Safari tab versus home-screen web app.
2. `spikes/asr-bakeoff`: a CLI that takes a folder of lecture audio files with reference transcripts and a term list per lecture, runs each configured provider (live-streaming mode simulated at real-time speed, and batch mode), and writes a Markdown report with WER and CER (jiwer, normalized), glossary-term recall, and final-segment latency p50/p95. Implement provider adapters for Mistral Voxtral Realtime and Voxtral Mini Transcribe V2 first, with the adapter interface ready for Soniox, Gladia, Deepgram, and a local Whisper or Parakeet run. API keys come from environment variables.

Done when: I can run both spikes from their READMEs. Do not integrate spike code into the apps; the production versions get built properly in later phases.

## Milestone C — Phase 1 Foundation

Implement exactly this, following blueprint sections 5, 8, 9, 10 and 11:

1. Tables and Alembic migrations: `users`, `user_roles`, `invitations`, `institutions`, `languages` (seed en, fr, ar with rtl, zh-Hans), `user_sessions`, `analytics_events` (monthly partitions, created by a migration plus a job that creates the next month), `audit_log`, `system_settings`.
2. Auth: student registration (full name, email, password) with email verification required before access; login, logout, password reset; admin invites a teacher or admin by email using the Supabase invite flow, the invitee sets a password and lands on their dashboard; `users` row created on first verified login or invite acceptance. FastAPI verifies access tokens with the project JWKS.
3. Policy module with `can(user, action, resource)` and a generated authorization-matrix test that covers every endpoint for every role and membership combination.
4. Admin endpoints and screens: list users with filters, invite teacher/admin, grant/revoke roles (an admin cannot remove their own last admin role), disable/enable account; audit log viewer.
5. Analytics foundation: event registry, `POST /api/v1/events` (batched, max 50, idempotent by client `event_id`), server-side auth and session events, `user_sessions` with 30-minute inactivity timeout, and a 2 kB client SDK in the web app that batches and flushes with `sendBeacon` on page hide.
6. Web app: sign-up, verify-email notice, login, reset password, accept-invite, and role-aware dashboards for student, teacher and admin (empty states only — courses come in Phase 2), profile page with preferred language.
7. Tests: unit tests for policy and event validation, API tests for every endpoint, the authorization matrix, and Playwright E2E for: student signs up and verifies; admin invites teacher and teacher activates; student cannot reach any admin or role endpoint.

Done when: all of the above passes in CI, and I can demonstrate the three journeys locally.

Start now with Milestone A: read `docs/blueprint.md`, then show me your plan for Milestone A and list any blueprint points you think are unclear or wrong.
