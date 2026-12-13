# Handoff: read this first

This file is for a new developer and their Claude, taking over the project. Read it, then
`CLAUDE.md`, then `docs/blueprint.md`. Those two files stay the rules; this one says
where the work stands and how to carry on.

Written on 2026-12-05, at commit "WIP Milestone E" on `main`.
Updated on 2026-12-08 with the Milestone E recorder, Milestone F student live delivery,
Milestone G final transcript review, Milestone H translation, Milestone I study
materials, Milestone J analytics and Milestone K hardening.
Updated on 2026-12-13 with Milestone L (uploads and slides) and the free hosting work
in progress (section 6, "Free hosting").

## 1. What the project is

An AI lecture assistant for international students at French universities. A teacher
records a lecture on a phone. The audio is transcribed (and later translated) live for each
student. After the lecture it becomes a corrected transcript, notes, a summary and
flashcards that the teacher reviews and publishes. Roles: student, teacher, admin.

- `docs/blueprint.md`: the source of truth for architecture and scope (phases P0–P6).
- `docs/adr/`: decisions that refine the blueprint (0001–0031 so far).
- `CLAUDE.md`: stack, layout, commands, non-negotiable rules. Claude loads it automatically.
- `Project-Overview.pdf`: a 4-page visual summary of the milestones and the architecture.
- `KICKOFF_PROMPT.md`: the original brief and the working method (milestones A–C written out).

## 2. Getting the code

The code is public at **https://github.com/Specktreon/lecture-assistant**:

```
git clone https://github.com/Specktreon/lecture-assistant.git
```

Everything needed is in the repository; nothing is sent separately. To push changes,
ask the owner (GitHub user `Specktreon`) to add you as a collaborator (repo → Settings →
Collaborators), or work on your own fork and open pull requests.

## 3. What is NOT in the repo (create your own)

Secrets are never committed. Create them yourself:

- `.env` at the repo root: copy `.env.example` and fill it in. Supabase keys come from
  `supabase status` after `supabase start` (see README). Choose your own `HASH_SALT`
  (any long random string). For the local admin account and E2E variables
  (`SEED_ADMIN_PASSWORD`, `E2E_ADMIN_*`), choose your own values.
- `infra/supabase/signing_keys.json`: generated locally, see ADR 0007 and the README.
- `node_modules/`, `apps/api/.venv/`: install with `pnpm install` and
  `uv sync` (in `apps/api`).
- Never commit `.env`, `.env.*` backups or `signing_keys.json`.

## 4. Setting up a machine

Follow `README.md` ("Prerequisites", "Run"). In short: Node + pnpm, Python 3.12 with
`uv`, Docker (for Valkey/Redis), the Supabase CLI. Then `make dev`, or the steps below.

Notes from the original Windows machine, in case you hit the same problems:

- **Ports 8000/8001 may be blocked on Windows** (Hyper-V reserves 7980–8079). There the API
  ran on **8400** and the ingest on **8401**. In `.env` set
  `NEXT_PUBLIC_API_BASE_URL=http://localhost:8400`, `E2E_API_URL=http://localhost:8400` and
  `INGEST_PUBLIC_URL=ws://localhost:8401`. On macOS/Linux the defaults (8000/8001) are fine.
- No `make` on Windows: run the commands from the `Makefile` by hand.
- Start the stack without Make: `docker compose -f infra/docker-compose.yml up -d redis`, then
  `supabase start --workdir infra`, then `alembic upgrade head` in `apps/api`
  (`uv run alembic upgrade head`; on Windows add `--with tzdata`), then run the API
  (`uv run uvicorn lecture_assistant.entrypoints.api:create_app --factory --port 8400`),
  the ingest (`...entrypoints.ingest:create_app --factory --port 8401`) and `pnpm dev`.
- API tests need a disposable Postgres: set
  `TEST_DATABASE_URL=postgresql+asyncpg://postgres@localhost:<port>/<db>` (any empty
  database; the tests drop and recreate the `public` schema). Without it, DB tests skip.
- Local E2E (from `apps/web`): load `.env` into the shell, set
  `AUTH_RATE_LIMIT_PER_MINUTE=1000`, make sure nothing else uses the API port, then
  `pnpm e2e`. If Playwright's Chromium will not launch, set `E2E_BROWSER_CHANNEL=msedge`
  (or `chrome`).
- The git pre-commit hook runs ruff, mypy (through `uv`), prettier and eslint, so `uv`
  must be on PATH when you commit. If prettier changes files, `git add` and commit again.

## 5. How the owner wants Claude to work

- Milestone by milestone: show a short plan, build, run lint + typecheck + tests, commit,
  push, check CI is green, then **stop and summarize**, and wait for approval.
- Build only what the milestone asks. Ask before adding any dependency or paid service.
- **Keep everything free**: local or free-tier options first; flag anything that costs money.
- Work autonomously inside a milestone; don't stop for small decisions.
- Every non-trivial decision gets an ADR in `docs/adr/`.

## 6. Where the work stands

| Milestone                                              | Blueprint | State              |
| ------------------------------------------------------ | --------- | ------------------ |
| A Repository foundation                                | —         | done               |
| B Risk spikes (`spikes/`)                              | P0        | done               |
| C Foundation: auth, roles, admin, analytics, web shell | P1        | done               |
| D Courses, enrollments, lectures (`3c7ae5b`)           | P2        | done, CI green     |
| **E Recording to transcript**                          | P3 part 1 | **done, CI green** |
| **F Live delivery to students**                        | P3 part 2 | **done, CI green** |
| **G Final transcript and teacher review**              | P4        | **done, CI green** |
| **H Translation**                                      | P5        | **done, CI green** |
| **I AI study materials**                               | P6        | **done, CI green** |
| **J Analytics**                                        | P7        | **done, CI green** |
| **K Hardening and pilot**                              | P8        | **done, CI green** |

The owner approved splitting blueprint P3 into E and F, and chose **local faster-whisper**
as the live speech engine (free, runs on the teacher's own GPU). CI uses the scripted
`ReplayASR`, so no model or key is needed in tests.

### Milestone E: implemented

- Migration 0003: `recording_sessions`, `audio_chunks`, `transcripts`, `transcript_segments`.
- API (`apps/api/src/lecture_assistant/live/router.py`):
  - `POST /lectures/{id}/recording-sessions` starts a recording (consent required,
    one open recording per lecture). It returns a single-use 60 s ticket and the
    ingest URL.
  - `POST /recording-sessions/{id}/ticket` renews the ticket; `/pause`, `/resume` and
    `/stop` change the state. All of these are audited.
  - `GET /lectures/{id}/live/state?after_seq=` returns the session and transcript lines.
  - The authorization matrix test covers all of these endpoints.
- Ingest process (`live/ingest.py`, `live/recorder_ws.py`, `entrypoints/ingest.py`):
  - The WebSocket is `/ws/v1/record/{session_id}?ticket=...`.
  - Each binary frame is a 4-byte big-endian sequence number plus 100 ms of 16 kHz mono
    PCM16 (3200 bytes).
  - Messages are documented at the top of `recorder_ws.py`: hello, ack (every second),
    status, partial, final, warning, stopped, plus close codes 4401, 4409, 4410 and 4400.
  - Frames go to an on-disk spool (`live/spool.py`), then into 30 s WAV chunks in the
    audio store (`live/storage.py`, a local folder).
  - Recognition runs in its own task and reconnects on failure. Archiving never depends
    on it.
  - The ingest recovers after a restart from the spool and Postgres.
- `ai/`:
  - `asr.py` holds the interfaces.
  - `replay.py` is the scripted fake.
  - `whisper_local.py` is local Whisper. Install it with `uv sync --extra whisper`
    (a large download; it uses a CUDA GPU if there is one).
- Tests:
  - `test_live_api.py`: recording API.
  - `test_ingest.py`: fault injection (duplicate, out-of-order and lost frames, restart,
    ASR failure).
  - `test_recorder_ws.py`: the WebSocket end to end.
  - `test_audio_units.py`: spool, storage, replay and Whisper units.
- Web: `apps/web/src/lib/recorder/` and `components/recorder/`.
  - `pcm.ts` resamples to 16 kHz and cuts 100 ms frames. It also has the level meter and
    capture-gap detection.
  - `frame-store.ts` is the unacknowledged-frame buffer, with a memory version and an
    IndexedDB version.
  - `connection.ts` is the WebSocket client: ticket renewal, reconnect with backoff,
    resend after hello_ack, stop.
  - `apps/web/public/recorder-worklet.js` is an AudioWorklet that posts float blocks to
    the page.
  - The worklet preserves buffer length before transfer; PCM resampling preserves phase
    at arbitrary chunk boundaries and flushes the final partial frame.
  - Recorder writes, reconnect replay and stop are serialized. IndexedDB writes wait
    for transaction completion. Permanent ticket errors stop capture/reconnection.
  - Unit, component and browser recording tests now cover the recorder.

### Milestone E: completed work since the original handoff

- Staff recorder routes `/recorder` and `/lectures/[lectureId]/record`, with a lecture
  Record button, consent, microphone capture, timer, level meter, connection state,
  wake lock, interruption warnings, live transcript and explicit demo-text notice.
- Pause closes the microphone immediately, including when its API call fails. Resume
  starts a fresh audio graph. Background/refetch/network errors preserve the recorder.
- Safe stop waits for buffered audio and archival confirmation; the API fallback
  explicitly warns about unsent audio. Reload recovery uses server and IndexedDB cursors.
- EN/FR recording messages/errors and recording API type exports are present.
- Playwright starts replay ingest, generates a synthetic microphone WAV, and exercises
  recording/pause/resume/stop, reload recovery and offline buffering/replay.
- Docker has an app-owned persistent `recording-data` volume. The optional
  `INSTALL_WHISPER=true` shell build argument installs the heavier real ASR adapter.
- Backend regressions cover concurrent starts/controls, overlapping transcript writers,
  stop during final persistence, malformed control bounds and ticket-renewal auditing.
  WebSocket access-shaped logs are suppressed so tickets and client IPs are not logged.
- ADRs 0016–0018, README and CLAUDE.md describe the protocol, storage and local ASR.

Local validation on 2026-12-08: API lint/format/mypy and all 325 API tests passed
against disposable Postgres 17, including the public-role migration checks. Web lint,
format, typecheck, all 181 JavaScript tests (170 web, 10 recorder spike, 1 API client),
OpenAPI regeneration without schema drift and the production build passed. All three
recording Playwright journeys passed against the real API/ingest/database and existing
fake auth/rate limiter. Full Supabase auth journeys and Docker builds are verified by
remote CI; this machine does not have Docker/Supabase installed.

Remote CI passed for source revision `ce39f7b` on 2026-12-08, including the full
Supabase browser journeys and Docker storage checks:
https://github.com/kingkorter/lecture-assistant/actions/runs/48048125145.
A real iPhone interruption/soak test and actual Whisper hardware/accuracy evaluation
remain required before using this recorder for a real lecture.

### Known follow-ups outside Milestone E

- Clear account-specific query caches on cross-tab account changes (the original audit
  identified stale profile/course/admin data after shared tokens change).
- Hide or disable sidebar links for later screens until their routes exist.

### Milestone F: implemented

- `live/events.py`: bounded Redis Streams with a deterministic memory adapter; replay,
  trimming, expiry, blocking reads and a session-aware source-status projection.
- Ingest publishes committed finals, transient partials, status and gaps without
  depending on Redis for recording/archival. Bounded publication and periodic source
  refresh recover after Redis restarts.
- `GET /lectures/{id}/live`: bearer-authenticated SSE, `Last-Event-ID`, recent snapshots,
  replay and 15-second database reconciliation. It releases DB connections before
  streaming, rechecks uncached permissions/logout state and closes on token expiry.
- Students open **Watch live** on a lecture. `/lectures/[lectureId]/live` shows original
  speech, partial/final text, separate source/viewer connection status, unreviewed and
  demo notices, font/spacing controls, Jump to live and throttled final-only ARIA output.
- The small generated-client SSE reader needs no new dependency. It preserves cursors
  only after complete events, paginates missing finals without jumping past gaps,
  aborts on account changes and hides text after permanent access denial. Same-account
  token refresh preserves the reader, history, scroll position and reading preferences.
- Live joined/left and visible-time heartbeat events contain no transcript text. The
  analytics SDK now acknowledges queued event IDs rather than removing by stale batch
  length, fixing overlapping beacon/request flush loss.
- `scripts/load_live.py`: actual HTTP fan-out smoke tool. Supply a disposable account's
  token through `LIVE_LOAD_TOKEN`, wait for readiness, then record. No text/token output.
- ADR 0019, README and CLAUDE.md document the protocol, operations and validation.

Local validation on 2026-12-08: all 370 API tests passed with Postgres 17 and Valkey,
including authorization/expiry, snapshot races, lost publications, trim/replay,
300-reader fan-out and ten-lecture isolation. All 210 JavaScript tests passed (199 web,
10 recorder spike, 1 API client), together with lint, formatting, strict type checks,
client generation and production build. Three recorder and two enrolled-student live
Playwright journeys passed with real API/ingest/Postgres/Valkey and existing fake auth.
The live tests cover student network recovery/deduplication and enrollment revocation.
A 390 px mobile layout was inspected.

A separate 10-second real HTTP run established 300 viewers, delivered both finals to
every viewer (600 total), and saw zero failed connections or duplicate final events.
Redis-to-viewer delivery was approximately 23 ms p50 / 39 ms p95 on this machine;
these figures exclude ASR and are a short local smoke test, not a pilot capacity result.

Remote CI is being verified before closing Milestone F. No dependencies or paid
services were added. Translation and teacher-reviewed post-lecture material remain
future milestones.

### Milestone G: implemented

- Migration 0004: `processing_jobs`, `recordings`, and the lecture's
  `transcript_published_at/_by`.
- Jobs (`jobs/`, ADR 0020): a Postgres job table enqueued in the same transaction that
  ends a recording. The arq worker polls it every `JOBS_POLL_SECONDS` and claims rows
  with `SKIP LOCKED`; stale jobs are reclaimed, failures retry with backoff, and a job
  waits while the lecture is still being recorded. `python -m lecture_assistant.jobs`
  runs due jobs once.
- Final transcript job: joins each session's 30 s chunks into `master.wav` (missing
  chunks become silence), runs `BatchASR` (local faster-whisper `WHISPER_BATCH_MODEL`
  with word timings, or `ReplayBatchASR`; ADR 0022) and stores a new `final` version.
  The live version is never changed; teacher corrections are never replaced (ADR 0021).
- Transcript API (`transcripts/router.py`): `GET /lectures/{id}/transcript` (paged;
  students only after publish, otherwise 404 `transcript-not-published`),
  `PATCH …/transcript/segments/{seq}` (first edit copies into a `corrected` version;
  optimistic `transcript_id`, 409 when stale; audited), `…/publish`, `…/unpublish`,
  `…/reprocess` (audited), and `GET /audio/{token}` for signed, expiring playback links
  with Range support (ADR 0023). The request log now records route templates, so
  tokens in paths never reach the logs.
- Web: **Transcript** on every lecture opens `/lectures/[lectureId]/transcript`. Staff
  see the version, processing status, Publish/Unpublish, Transcribe again, a player,
  ▶ time buttons that play each line, inline editing (Escape cancels) and wavy
  underlines on words recognised with low confidence. Students get a read-only view
  once published.
- Tests: job queue and job (8), transcript API (10), worker cron, log redaction, the
  authorization matrix (6 new endpoints), 9 Vitest cases, and an E2E journey (record,
  run jobs, play, correct, publish, student reads).

### Milestone H: implemented

- Translator interface (`ai/translate.py`, ADR 0024): a deterministic fake (default)
  and a free local Ollama client (`TRANSLATOR_PROVIDER=ollama`, default model
  `qwen2.5:7b`). No paid service.
- Migration 0005: `translation_units` (one sentence in one language) and the
  `translate_transcript` job kind.
- Sentence assembly (`transcripts/sentences.py`): punctuation, 8 s, or session change;
  existing unit boundaries never move.
- Live translation (`live/translation.py`, ADR 0025) runs in the ingest, only for
  languages that connected viewers asked for (`?lang=` on the SSE stream, kept in a
  Redis set with a TTL). Four tries, then `translation.failed`.
- Delivery: `?lang=` on `/live`, `/live/state` and `/transcript` returns or streams only
  that language's units.
- Batch: the final-transcript job enqueues `translate_transcript`; a correction drops
  the overlapping units and enqueues it again, so only that sentence is re-translated.
- Web: reading-language picker (saved per device), interlinear layout, hide-original
  toggle, RTL for Arabic, "translation unavailable" note; live and transcript pages.
- Tests: sentences (6), translator (9), translation integration (10), Vitest (live,
  events, interlinear, transcript), and the live E2E journey reads in Arabic.

### Milestone I: implemented

- `LLMClient` (`ai/llm.py`, ADR 0026): a deterministic fake (default) and a free local
  Ollama JSON client (`LLM_PROVIDER=ollama`, default model `qwen2.5:7b`).
- Migration 0006: `generation_runs`, `materials`, `material_versions`, `flashcards`,
  `flashcard_reviews`, lecture publication columns and the `generate_materials` job.
- Generation (`materials/generate.py`): outline per 200-line window, notes and cards
  per section citing transcript line numbers, summary from the notes, a fact check per
  section. Uncited items are dropped; doubted items are flagged.
- Review: block editor (no TipTap, no new dependency), summary editor, card table
  (approve, reject, edit, add), publish refused while anything is flagged,
  "Generate again". Everything is audited.
- Students: published notes and summary with time chips linking to the transcript
  line, and a flashcard study page with an SM-2 schedule (ADR 0027).
- Tests: materials API and job (16), authorization matrix (10 new endpoints), Vitest
  (materials and study pages), and an E2E journey (record, run jobs, publish, student
  reads and studies).

### Milestone J: implemented

- Migration 0007: `daily_metrics` (one long table: day, scope, key, metric, value) and
  a per-user index on `analytics_events`.
- Rollups (`analytics/rollup.py`, ADR 0028): one local day rebuilt idempotently from
  sessions, events and domain tables; the worker reruns today and yesterday hourly;
  `python -m lecture_assistant.analytics --days N` backfills.
- `GET /admin/analytics/dashboard` (rollups only) and `GET /me/activity` with a JSON
  export of the caller's own data.
- Web: `/admin/analytics` (KPI row, weekly SVG charts with table views, users,
  learning, materials, teaching, top courses and lectures, languages, AI jobs) and
  `/activity`. The app now emits the usage events the metrics need.
- Not measured yet (ADR 0028): live latency, downloads, AI cost (local models).
- Tests: rollup correctness against a seeded day (time-zone boundary included),
  dashboard and activity API, authorization matrix, Vitest, and an E2E journey.

### Milestone K: done (approved, CI green)

- Retention (ADR 0029): periods in `system_settings` (audio 90 days after publication,
  raw events 13 months), edited by admins on the settings page; nightly worker job and
  `python -m lecture_assistant.retention`; teachers delete a lecture's audio early.
- GDPR: `GET /me/export` (all personal data as JSON) and `DELETE /me` (password check,
  last admin protected, audited). Migration 0008 drops the audit log's actor foreign
  key so erasure never rewrites the append-only log.
- `GET /courses/{id}/analytics` and a teacher page; groups under 5 are withheld.
- Hardening: API security headers, per-request nonce CSP on the web app, dependency
  audits clean (`docs/security-review.md`).
- Accessibility: automated WCAG spec on every CI run, a mobile menu, reflow fixes
  (`docs/accessibility-audit.md`). Sidebar links to unbuilt screens (flashcards
  overview, review queue, system status) were removed.
- Docs: `docs/runbook.md`, `docs/pilot/pilot-guide.md`, `docs/pilot/privacy-notice.md`.

### Milestone L: upload and slides (implemented)

- Upload an existing recording (ADR 0030): browser decoding to 16 kHz mono PCM16,
  resumable 30-second pieces, `uploading` session status, then the usual final
  transcript, translations and materials. Page: `/lectures/{id}/upload`.
- Lecture slides: one PDF per lecture (pypdf text per page, migration 0009). Whisper
  gets a vocabulary prompt; notes and flashcards prompts get the closest pages
  (`PROMPT_VERSION` m3); citations still point at transcript lines only. Students
  download slides once materials are published.
- Fixed before L: partial transcript translations (a failed sentence no longer stops
  the job; the transcript page shows translation progress), the EN/FR interface
  switch, and Whisper on Windows.

### After Milestone K

The milestone plan (A–K, blueprint P0–P8) is complete, plus Milestone L. What remains
is the pilot itself, the decisions in blueprint section 17, the screens listed as not
built above, and putting the app online (next section).

### Free hosting: in progress (current task)

**Working from a fork?** Use your fork's URL wherever the docs say
`Specktreon/lecture-assistant`. GitHub disables Actions on new forks: open the
Actions tab and enable them (CI and the daily keep-alive need it). Repository
variables are not copied: set `KEEPALIVE_URL` in the fork. Vercel and the server
should pull from the fork.

The owner wants the app online at **zero cost** (speed does not matter). The choice is
recorded in ADR 0031; the original brief is `docs/hosting/free-hosting-brief.md`; the
step-by-step procedure is `docs/hosting/deploy.md`.

Done (in the repo, tested locally):

- `infra/production/`: `docker-compose.yml` (Caddy, api, ingest, worker, Valkey,
  Ollama, plus `migrate` and `pull-model` tools), `Caddyfile` (one hostname, `/ws/*` to
  the ingest, SSE unbuffered), `production.env.example` (CPU Whisper, `qwen2.5:3b`,
  long timeouts), `scripts/backup.sh` (nightly `pg_dump`, shellcheck clean).
  `docker compose config` and `caddy validate` pass.
- The backend image builds for `linux/arm64` with Whisper (uv resolves for aarch64;
  NVIDIA libraries skipped there); faster-whisper and ctranslate2 load with int8 on
  CPU. `scripts/` is now in the image so `seed_admin.py` runs in production.
- `GET /readyz` (runs `SELECT 1`, 503 when the database is down) and the daily
  `.github/workflows/keepalive.yml` (does nothing until `KEEPALIVE_URL` is set).

- Checked against the providers' current limits (see the update in ADR 0031): the free
  Oracle VM is now 2 OCPUs and 12 GB, database connections fit Supabase's 15-client
  pooler (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`), and the database link requires TLS.

Not done yet (needs the owner's accounts, or comes next):

1. Create the accounts (Supabase, Oracle, DuckDNS, Vercel, Brevo): the owner does this.
   Account sign-ups, passwords and keys are the owner's to enter; Claude must not.
2. Follow `docs/hosting/deploy.md` on the real VM and fix what breaks. Most likely
   spots: Supabase JWT signing keys (must be ES256), Auth email settings, Vercel
   building the pnpm workspace (`ENABLE_EXPERIMENTAL_COREPACK=1`), CORS and CSP with
   the real hostnames.
3. Measure CPU speed on the VM (live captions with `WHISPER_MODEL=base`, final
   transcript with `small`, notes with `qwen2.5:3b`) and tune the models and timeouts
   in `production.env.example`; record the numbers in ADR 0031.
4. Optional: a local dress rehearsal of `infra/production` against the local Supabase
   stack, with `SITE_DOMAIN=localhost`.
5. Update `docs/runbook.md` and `docs/pilot/privacy-notice.md` with where data lives
   once deployed (Supabase region, the VM's region).

## 7. A good first message to Claude

> Read HANDOFF.md, CLAUDE.md and docs/blueprint.md, then ADR 0031 and
> docs/hosting/deploy.md. Check that CI on `main` is green. We are putting the app
> online for free: continue with section 6, "Free hosting: not done yet", following
> the working method in section 5. Ask me whenever a step needs one of my accounts.
