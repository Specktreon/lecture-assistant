# Lecture Assistant

AI lecture assistant for international students in French universities. Architecture:
[`docs/blueprint.md`](docs/blueprint.md). Decisions: [`docs/adr/`](docs/adr/). Contributor and
agent guide: [`CLAUDE.md`](CLAUDE.md).

## Prerequisites

Use Linux, macOS or **WSL2 on Windows** (clone the repo inside the WSL filesystem, not under
`/mnt/c` or `/mnt/d`, for file-watching and Docker performance). See ADR 0007.

- Docker with Compose v2 (Docker Desktop with the WSL2 backend on Windows)
- [Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started)
- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 itself)
- Node.js 26 (`.nvmrc`) and pnpm (`corepack enable` or `npm i -g pnpm`)
- GNU make

## Run

```bash
make dev     # first run: creates .env, installs deps, starts everything
```

| Service                  | URL                           |
| ------------------------ | ----------------------------- |
| Web app                  | http://localhost:3000         |
| API docs                 | http://localhost:8000/docs    |
| Ingest health            | http://localhost:8001/healthz |
| Supabase Studio          | http://localhost:54323        |
| Local mail (auth emails) | http://localhost:54324        |

`make stop` stops the containers and Supabase. `make help` lists all commands.

Fill `SUPABASE_ANON_KEY` and `SUPABASE_SERVICE_ROLE_KEY` in `.env` from
`supabase status --workdir infra`, then create the first admin:

```bash
make seed-admin EMAIL=you@example.org   # sends an invitation email (see local mail)
```

With `SEED_ADMIN_PASSWORD` set, the admin account is created directly instead.
Students sign up at `/signup`; teachers and admins are invited from `/admin/users`.

Admins create courses and assign teachers at `/admin/courses`. Teachers schedule lectures
and share the course join code (or `/join/{code}`) with students, who join from
`/courses`. A lecture link (`/l/{token}`) opens the lecture for course members only.

## Record a lecture

Course staff open a lecture and choose **Record**, or pick a lecture from `/recorder`.
Confirm that everyone present has been informed, grant microphone access, and start.
The recorder shows elapsed captured audio, microphone level, connection state and the
unreviewed transcript. Pause closes the microphone; Resume starts a fresh capture.
Keep the recorder in the foreground: screen wake lock is best effort, and phones can
interrupt capture when locked or backgrounded.

Unacknowledged audio is kept in IndexedDB and resent after a network interruption.
After reloading, choose **Continue recording** to recover the open session. Normal Stop
waits for buffered audio and the ingest's **Recording safe** confirmation. **Stop without
waiting** is a fallback: audio still buffered on the phone may not have reached the server.

The default `ASR_PROVIDER=replay` generates scripted demo text, not recognition of
microphone speech. For real free local recognition, install the optional Whisper extra:

```bash
uv --directory apps/api sync --extra whisper
# In .env: ASR_PROVIDER=whisper, WHISPER_DEVICE=auto, WHISPER_MODEL=large-v3-turbo
```

For Docker, explicitly build the heavier image before starting the stack:

```bash
INSTALL_WHISPER=true docker compose -f infra/docker-compose.yml build
docker compose -f infra/docker-compose.yml up -d
```

`INSTALL_WHISPER` is a shell build variable; putting it only in `.env` does not enable
the Compose build argument. Whisper downloads model weights on first use and runs on
CPU unless CUDA is available inside the process/container. A teacher's phone must use
HTTPS for microphone access, with `INGEST_PUBLIC_URL` pointing to a reachable `wss://`
address. Localhost works for development on the same computer.

`INGEST_SPOOL_DIR` and `AUDIO_STORE_DIR` default to `.data/spool` and `.data/audio`.
Docker stores both in the persistent `recording-data` volume shared by the backend
processes. `make stop` preserves it; `docker compose down -v` deliberately removes it.
Back up this data together with Postgres. See ADRs [0016](docs/adr/0016-recording-sessions-and-ingest-protocol.md),
[0017](docs/adr/0017-local-audio-storage.md) and [0018](docs/adr/0018-local-whisper-and-replay-asr.md).

## Upload a recording or slides

A teacher who already recorded a lecture (on a phone, for example) opens the lecture,
chooses **Upload a recording**, picks the audio or video file and confirms consent.
The browser converts it and uploads it in 30-second parts; an interrupted upload
resumes where it stopped. The worker then makes the same final transcript,
translations, notes and flashcards as after a live recording.

The **Slides** section of a lecture takes one PDF. Its text helps Whisper spell
technical terms and helps the notes follow the lecture's structure; every note still
cites the transcript. Students can download the slides once the notes are published.
See [ADR 0030](docs/adr/0030-recording-upload-and-slides.md).

## Follow a lecture live

Enrolled students open a lecture and choose **Watch live**. The live page shows the
original spoken language, finalized lines and a changing partial line, with a clear
**Live — unreviewed** label. Font size and line spacing are adjustable. Scrolling up
pauses automatic following; **Jump to live** returns to the newest speech.

The page reconnects and fills missing transcript lines after a network interruption.
It distinguishes the viewer's connection from an interrupted recording source and
shows when the teacher pauses or ends recording. Removing enrollment, disabling an
account or archiving the course ends existing live access at the next periodic access
check (about 15 seconds); new requests are checked immediately.

API and ingest must share `REDIS_URL`. Live events use bounded Redis Streams; durable
finals remain in Postgres and snapshots repair missed/expired events. Settings in
`.env.example` control the 20,000-event limit, 24-hour expiry and bounded ingest
publication timeout. See [ADR 0019](docs/adr/0019-student-live-delivery.md).

## Check

```bash
make lint typecheck test
```

API tests need a Postgres 17 database: set `TEST_DATABASE_URL` (CI uses a service
container; without it, database tests are skipped locally). Set `TEST_REDIS_URL` to a
disposable Valkey/Redis database to include the real stream replay and fan-out tests;
CI supplies both services.

End-to-end journeys (sign-up, invitation, access control, courses, recording and live viewing)
need the local Supabase stack and Redis running and a seeded admin:

```bash
E2E_ADMIN_EMAIL=admin@example.com E2E_ADMIN_PASSWORD=... pnpm --filter @lecture-assistant/web e2e
```

Playwright starts API, ingest and web processes. Its ingest uses `ReplayASR` with a
committed text script and Chromium uses a generated synthetic microphone WAV. No real
microphone or Whisper model is needed. Stop existing API/ingest processes before this
run so Playwright can configure the replay engine. Override `E2E_API_URL` and
`E2E_INGEST_URL` together when the default ports are unavailable.

To exercise 300 real HTTP viewers, use a disposable enrolled student's or course
staff's access token in the environment:

```bash
LIVE_LOAD_TOKEN=... uv --directory apps/api run python scripts/load_live.py \
  --lecture-id <lecture-uuid> --clients 300 --seconds 30
```

Wait for `ready_viewers`, then start recording. The tool ramps connections, measures
after all viewers have received a snapshot, and exits nonzero if any connection fails
or a viewer receives no finalized line. It prints counts and delivery latency without
printing credentials or transcript text. Redis-to-viewer latency excludes ASR time.
The local 10-second smoke run delivered two finalized lines to each of 300 viewers,
with no failures/duplicates and about 39 ms p95 delivery latency. Longer device/model
tests are still required for lecture-day capacity and end-to-end speech latency.

### Final transcript and review (Milestone G)

When a recording stops, the ingest enqueues a `final_transcript` job in the same
transaction (ADR 0020). The `worker` polls `processing_jobs` every `JOBS_POLL_SECONDS`,
joins the archived audio into one WAV per recording session and transcribes it again
with word timings (`WHISPER_BATCH_MODEL` with `ASR_PROVIDER=whisper`, otherwise the
replay script). To run due jobs immediately without the worker:

```
uv --directory apps/api run python -m lecture_assistant.jobs
```

Teachers open **Transcript** on a lecture to play any line, correct it, see uncertain
words underlined, and publish it. Students see the transcript only once published.
Playback uses signed links that expire after `AUDIO_LINK_SECONDS` (ADR 0023).

### Translation (Milestone H)

Students pick a reading language on the live page and the transcript page. The
translation shows large, with the original smaller underneath (or hidden), right to left
for Arabic. Live sentences are translated in the ingest only for languages a connected
student chose; after the lecture a job translates the final transcript into every
enabled language, and a teacher correction re-translates only that sentence
(ADR 0025).

The default translator is a deterministic fake. For real translations, free and local,
install [Ollama](https://ollama.com), then:

```
ollama pull qwen2.5:7b
```

and set `TRANSLATOR_PROVIDER=ollama` (ADR 0024).

### Study materials (Milestone I)

After the final transcript, a job drafts notes, a summary and flashcards. Every note
cites the transcript lines it comes from, and a fact check flags what the transcript
does not support. Teachers open **Notes and flashcards** on a lecture to edit the
notes, decide on flagged items and cards, and publish. Students read the published
notes, jump from a citation to the transcript line, and study the flashcards with
spaced repetition (ADRs 0026–0027).

The default model is a deterministic fake. For real notes, free and local, use the same
Ollama model and set `LLM_PROVIDER=ollama`.

### Analytics (Milestone J)

Admins open **Analytics** for platform figures by week: active users, live hours,
flashcard ratings, notes read, time to publish, transcript correction rate, languages
and AI jobs. The worker rebuilds the figures every hour from first-party events and
the app's own tables (ADR 0028); to rebuild them now:

```
uv --directory apps/api run python -m lecture_assistant.analytics --days 30
```

Students open **My activity** to see their own study figures. Teachers open **Course
analytics** from the course page (figures from fewer than 5 students are hidden).

### Privacy, retention and operations (Milestone K)

- Settings → **Your data**: download everything stored about you, or delete your
  account. Admins set how long audio and raw activity are kept (**Data retention**);
  the worker deletes older data every night, or now with
  `uv --directory apps/api run python -m lecture_assistant.retention`.
- `docs/runbook.md` (lecture days, backups, data requests, incidents),
  `docs/security-review.md`, `docs/accessibility-audit.md`, and the pilot guide and
  privacy notice in `docs/pilot/`.
