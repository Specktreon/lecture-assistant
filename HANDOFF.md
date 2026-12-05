# Handoff: read this first

This file is for a new developer and their Claude, taking over the project. Read it, then
`CLAUDE.md`, then `docs/blueprint.md`. Those two files stay the rules; this one says
where the work stands and how to carry on.

Written on 2026-12-05, at commit "WIP Milestone E" on `main`.

## 1. What the project is

An AI lecture assistant for international students at French universities. A teacher
records a lecture on a phone. The audio is transcribed (and later translated) live for each
student. After the lecture it becomes a corrected transcript, notes, a summary and
flashcards that the teacher reviews and publishes. Roles: student, teacher, admin.

- `docs/blueprint.md`: the source of truth for architecture and scope (phases P0–P6).
- `docs/adr/`: decisions that refine the blueprint (0001–0015 so far).
- `CLAUDE.md`: stack, layout, commands, non-negotiable rules. Claude loads it automatically.
- `KICKOFF_PROMPT.md`: the original brief and the working method (milestones A–C written out).

## 2. Getting the code

The code lives at **https://github.com/Specktreon/lecture-assistant** (private).

- **Option A (preferred):** ask the owner (GitHub user `Specktreon`) to add you as a
  collaborator (repo → Settings → Collaborators). Then
  `git clone https://github.com/Specktreon/lecture-assistant.git`.
- **Option B:** use the zip you received. It contains the full git history (`.git`), so
  `git log` works. To push later, you still need collaborator access (or your own fork:
  `git remote set-url origin <your repo>`).

If the latest commit ("WIP Milestone E") is missing from GitHub, use the zip: it was made
from the newer local state.

## 3. What is NOT in the zip or the repo (create your own)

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
- Start the stack without Make: `docker start la-valkey` (or `docker compose -f
infra/docker-compose.yml up -d valkey`), then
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

| Milestone                                              | Blueprint | State           |
| ------------------------------------------------------ | --------- | --------------- |
| A Repository foundation                                | —         | done            |
| B Risk spikes (`spikes/`)                              | P0        | done            |
| C Foundation: auth, roles, admin, analytics, web shell | P1        | done            |
| D Courses, enrollments, lectures (`3c7ae5b`)           | P2        | done, CI green  |
| **E Recording to transcript**                          | P3 part 1 | **in progress** |
| F Live delivery to students                            | P3 part 2 | next            |

The owner approved splitting blueprint P3 into E and F, and chose **local faster-whisper**
as the live speech engine (free, runs on the teacher's own GPU). CI uses the scripted
`ReplayASR`, so no model or key is needed in tests.

### Milestone E: done (backend complete, 303 API tests pass)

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
- Web, started: `apps/web/src/lib/recorder/`.
  - `pcm.ts` resamples to 16 kHz and cuts 100 ms frames. It also has the level meter and
    capture-gap detection.
  - `frame-store.ts` is the unacknowledged-frame buffer, with a memory version and an
    IndexedDB version.
  - `connection.ts` is the WebSocket client: ticket renewal, reconnect with backoff,
    resend after hello_ack, stop.
  - `apps/web/public/recorder-worklet.js` is an AudioWorklet that posts float blocks to
    the page.
  - **None of the web recorder code has tests yet**, and it has not run in a browser.

### Milestone E: remaining steps

1. **Recorder page** `/lectures/[lectureId]/record`, for course staff only:
   - a consent checkbox, then Start (`startRecording`);
   - microphone capture: `getUserMedia`, then the AudioContext and the worklet, then
     `FrameAssembler`, then `RecorderConnection.push(seq, frame)`;
   - a level meter, a connection status (connecting, open, reconnecting, stopping) and
     a wake lock (`navigator.wakeLock`);
   - a warning when the page goes to the background, and capture gaps reported through
     `captureDeficit`;
   - pause and resume (API call, and stop sending frames) and stop (`connection.stop`,
     with a "stop without waiting" fallback that calls the API stop);
   - partial and final lines shown as the transcript so far;
   - resuming an open recording after a reload: renew the ticket, then resend from
     IndexedDB;
   - add a "Record" button on the lecture page (`components/courses/lecture-page.tsx`)
     when `viewer.can_manage` is true and the lecture is not archived;
   - EN/FR strings in `apps/web/messages/{en,fr}.json` (a test enforces the same keys
     in both);
   - add the error codes `recording-in-progress` and `recording-ended` to
     `src/lib/errors.ts` and the messages;
   - export the new API types from `packages/api-client/src/index.ts`, for example
     `RecorderTicket`, `RecordingSessionOut` and `LiveState`.
2. **Vitest** for `pcm.ts`, `frame-store.ts` (memory store; IndexedDB through a fake or
   jsdom) and `connection.ts`, using a fake `SocketLike` (the interface is injectable).
3. **E2E** (Playwright): start the ingest in `playwright.config.ts` next to the API, with
   `ASR_REPLAY_SCRIPT` pointing to a small JSON script. Launch Chromium/Edge with
   `--use-fake-ui-for-media-stream --use-fake-device-for-media-stream
--use-file-for-fake-audio-capture=<wav>`. The test records a few seconds, checks that
   the scripted sentences appear, then stops. The CI workflow
   (`.github/workflows/`) must also start the ingest.
4. **ADRs**:
   - 0016: recording sessions and the ingest protocol (tickets, frames, acks, resend,
     spool, restart, stop flow, gaps);
   - 0017: audio storage (local folder behind the `AudioStore` interface, 30 s WAV
     chunks; object storage later);
   - 0018: the ASR engine (local faster-whisper, energy VAD with an adaptive floor,
     pause-based finals, ReplayASR in CI).
   - Also update README and CLAUDE.md (the ingest port, the `whisper` extra, the new
     env vars).
5. Run lint, typecheck and all tests. Run `make gen-client` (or its two commands) if the
   API changed; CI checks client drift. Commit, push, check CI, then stop with a
   Milestone E summary for the owner.

### Milestone F (next, after approval)

Live delivery to students: SSE over Redis Streams (the ingest publishes final and partial
lines; the API streams them) and a live view page for students. Catch-up after a
reconnect comes from `live/state?after_seq=`. Add load tests. Milestone F should write its
own small SSE reader instead of adding `@microsoft/fetch-event-source`. Translation per
student language follows the blueprint.

## 7. A good first message to Claude

> Read HANDOFF.md, CLAUDE.md and docs/blueprint.md. Help me set up this machine (section
> 4), then run the API tests to check the setup. Then continue Milestone E from
> "remaining steps", following the working method in section 5.
