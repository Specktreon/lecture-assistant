# 0031. Free hosting on one ARM VM, Supabase cloud and Vercel

- Status: accepted (deployment files ready; not yet deployed)
- Date: 2026-12-13

## Context

The owner wants the app online at no cost, every month, with no possible bill. Speed
and AI quality matter less: slow transcripts and notes are acceptable. The app has three
long-running backend processes (api, ingest, worker), a WebSocket recorder, SSE for live
captions, Redis Streams and the arq queue, plus local AI (faster-whisper and Ollama).

Free platform tiers (Render, Koyeb, Cloud Run, Railway trials) put services to sleep,
cut long connections, limit memory to 512 MB–1 GB, or end after a trial. Free AI APIs
have rate limits and send lecture audio to a third party.

## Decision

- **Backend on one Oracle Cloud "Always Free" Ampere A1 VM** (2 ARM cores, 12 GB RAM,
  up to 200 GB disk; see the update below), with `infra/production/docker-compose.yml`: Caddy, api, ingest,
  worker, Valkey and Ollama. Only Caddy is exposed (80/443).
- **AI stays local and on the CPU**: faster-whisper (`base` for live, `small` for the
  final transcript, int8) and Ollama `qwen2.5:3b`. No AI API, no key, and lecture audio
  never leaves our server. Timeouts and `JOBS_STALE_SECONDS` are raised for CPU speed.
- **One hostname** from DuckDNS; Caddy gets the certificate and routes `/ws/*` to the
  ingest and everything else to the API, with SSE unbuffered.
- **Postgres and Auth on Supabase cloud (free plan)** through the session pooler
  (the direct host is IPv6-only on the free plan; the transaction pooler breaks
  asyncpg). Emails through Brevo's free SMTP.
- **Web app on Vercel Hobby**, root directory `apps/web`.
- **Keep-alive**: a new `/readyz` endpoint runs `SELECT 1`; a daily GitHub Actions
  workflow calls it (repository variable `KEEPALIVE_URL`) so the free Supabase project
  never pauses. `/healthz` stays a pure liveness check.
- **Backups**: `infra/production/scripts/backup.sh`, a nightly `pg_dump` of the
  `public` and `auth` schemas to the VM disk, kept 7 days (the free plan has none).
- **ARM builds**: `uv` resolves for `linux/aarch64` too; the NVIDIA libraries of the
  `whisper` extra are skipped on aarch64. The image was built for `linux/arm64` with
  Whisper and imports faster-whisper and ctranslate2 (int8 on CPU) under emulation.
- Audio and slides stay on the VM disk (`LocalAudioStore`); no object storage yet.

## Consequences

- Cost: zero, as long as only Always Free shapes are used. Oracle requires a card at
  sign-up; the risk is someone upgrading the account. Free ARM capacity is often
  unavailable at first; retrying is the only free answer.
- Speed on 2 ARM cores is not yet measured (emulation is far too slow to judge). Live
  captions may lag; the fallback is `WHISPER_MODEL=tiny` or uploads only.
- One VM is a single point of failure; backups cover the database, not the audio.
- A free AI API (Groq) could later be added behind `ai/` interfaces for speed, at the
  cost of sending audio to a third party; not part of this decision.
- Moving files to object storage (Cloudflare R2, free 10 GB) is possible later behind
  the `AudioStore` protocol.

## Update, 2026-12-13: checked against the providers' current limits

- **Oracle halved the free Ampere A1 allowance in 2026**, from 4 OCPUs and 24 GB to
  2 OCPUs and 12 GB (Oracle's "Always Free Resources" page). This ADR first assumed the
  old figures. The stack stays the same, at about half the planned speed; the models in
  `production.env.example` were not changed and still have to be measured on the VM.
- **Oracle may reclaim idle free VMs**: CPU, network and memory all under 20% (CPU at
  the 95th percentile) over 7 days. The daily keep-alive call does not prevent this. A
  quiet period such as the holidays is a real risk, so dumps must be copied off the VM.
- **Supabase's free session pooler accepts 15 clients in total.** SQLAlchemy's defaults
  allowed 15 per process, 45 for our three. New settings `DB_POOL_SIZE` and
  `DB_MAX_OVERFLOW` (defaults unchanged) are 3 and 1 in production: 12 at most.
- **The database link now requires TLS** (`?ssl=require`). asyncpg otherwise falls back
  to plain text. This encrypts without checking the server's certificate; checking it
  needs Supabase's CA file on the VM and is left for later.
