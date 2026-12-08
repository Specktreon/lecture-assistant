# Handoff: read this first

This file is for a new developer and their Claude, taking over the project. Read it, then
`CLAUDE.md`, then `docs/blueprint.md`. Those two files stay the rules; this one says
where the work stands and how to carry on.

Written on 2026-12-05, at commit "WIP Milestone E" on `main`.
Updated on 2026-12-08 with the Milestone E recorder implementation and regression fixes.

## 1. What the project is

An AI lecture assistant for international students at French universities. A teacher
records a lecture on a phone. The audio is transcribed (and later translated) live for each
student. After the lecture it becomes a corrected transcript, notes, a summary and
flashcards that the teacher reviews and publishes. Roles: student, teacher, admin.

- `docs/blueprint.md`: the source of truth for architecture and scope (phases P0–P6).
- `docs/adr/`: decisions that refine the blueprint (0001–0018 so far).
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
| F Live delivery to students                            | P3 part 2 | next               |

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
- Fix analytics queue ownership when beacon and normal flushes overlap.
- Hide or disable sidebar links for later screens until their routes exist.

### Milestone F (next, after approval)

Live delivery to students: SSE over Redis Streams (the ingest publishes final and partial
lines; the API streams them) and a live view page for students. Catch-up after a
reconnect comes from `live/state?after_seq=`. Add load tests. Milestone F should write its
own small SSE reader instead of adding `@microsoft/fetch-event-source`. Translation per
student language follows the blueprint.

## 7. A good first message to Claude

> Read HANDOFF.md, CLAUDE.md and docs/blueprint.md. Check the latest Milestone E
> validation/CI, then follow the working method in section 5. Milestone F starts only
> after the owner approves the completed recorder milestone.
