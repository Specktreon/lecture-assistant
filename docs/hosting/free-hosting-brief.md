# Brief: host Lecture Assistant online for free

This brief is written for an AI coding assistant (or a person) who will put this project
online. Read `CLAUDE.md`, `HANDOFF.md` and `docs/blueprint.md` first. Follow the working
method in `CLAUDE.md`: show a plan, then build; ask before adding dependencies; record
decisions as an ADR (next number: 0031); never commit secrets.

> **Status (2026-12-13):** the deployment files are written and tested locally. Read
> [ADR 0031](../adr/0031-free-hosting.md), follow [deploy.md](deploy.md), and see
> HANDOFF.md section 6 ("Free hosting") for what is done and what is left.

## The one hard requirement

**Hosting must cost nothing, every month, with no surprise bills.** Speed and quality do
not matter. Slow transcripts, slow notes and a delay on live captions are all fine.

So:

- Use only "always free" tiers, never a trial that turns into a paid plan.
- Do not use any paid API, even a cheap one. Free API tiers with hard limits are allowed
  only as an optional extra (see "Optional" below).
- Set up billing alerts or budget limits at 0 wherever a provider asks for a card.
- If a step would need money, stop and ask the owner instead.

## Recommended setup (no AI API at all)

The app already runs fully on local, free software: faster-whisper for speech and
Ollama for translation and notes. A free cloud VM can run the same thing on CPU. It is
slow, but it is free, private (lecture audio never leaves our server) and needs the
fewest code changes.

| Part                                         | Where                                                                                          | Cost                                                                                                                 |
| -------------------------------------------- | ---------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| API, ingest, worker, Valkey, Ollama, Whisper | **Oracle Cloud "Always Free" Ampere A1 VM**: up to 4 ARM cores, 24 GB RAM, 200 GB disk, Ubuntu | Free. Oracle asks for a card to verify identity; stay on Always Free shapes only and do not click "Upgrade to paid". |
| Postgres + Auth                              | **Supabase cloud, free plan** (500 MB database)                                                | Free. The project pauses after 7 days without activity (see the keep-alive step).                                    |
| Web app (Next.js)                            | **Vercel Hobby** (free, non-commercial)                                                        | Free                                                                                                                 |
| HTTPS for the VM                             | **Caddy** on the VM, with a free hostname from **DuckDNS** (or `sslip.io`)                     | Free                                                                                                                 |
| Emails (invites, password reset)             | **Brevo** free SMTP (about 300 emails per day), set as custom SMTP in Supabase Auth            | Free                                                                                                                 |
| Audio and slide files                        | The VM disk (`AUDIO_STORE_DIR`), in the existing Docker volume                                 | Free                                                                                                                 |
| CI                                           | GitHub Actions (already set up; public repo)                                                   | Free                                                                                                                 |

AI settings on the VM:

- `ASR_PROVIDER=whisper`, `WHISPER_DEVICE=cpu`, a small model for live use
  (`WHISPER_MODEL=small` or `base`) and a better one for the final transcript
  (`WHISPER_BATCH_MODEL=small` or `medium`). Test which ones keep up on 4 ARM cores.
- `TRANSLATOR_PROVIDER=ollama` and `LLM_PROVIDER=ollama`, with Ollama on the same VM
  and a small model, for example `qwen2.5:3b` (or `qwen2.5:7b` if memory and patience
  allow). Raise `TRANSLATE_TIMEOUT_SECONDS` and `LLM_TIMEOUT_SECONDS` a lot (CPU is
  slow); jobs already retry.
- If live recognition cannot keep up on CPU, it is acceptable to turn live captions off
  online and rely on uploads plus the final transcript.

If Oracle has no free ARM capacity in the chosen region (common), retry later or try
another home region when creating the account. Do not pick a paid shape.

## Work to do

1. **Make the Docker image build on ARM (aarch64).**
   `apps/api/pyproject.toml` has `[tool.uv] required-environments` for Windows AMD64
   and Linux x86_64 only. Add `sys_platform == 'linux' and platform_machine == 'aarch64'`,
   regenerate `uv.lock`, and check that the Whisper extra (faster-whisper, ctranslate2)
   installs on aarch64 without the NVIDIA packages. Build with `INSTALL_WHISPER=true`.
2. **Production compose file** (`infra/docker-compose.prod.yml` or similar):
   api, ingest, worker, Valkey, Ollama and Caddy. No ports exposed except 80/443 on
   Caddy. Caddy routes `https://<host>/` to the API and the WebSocket path to the
   ingest (or use two hostnames). Persistent volumes for recordings, the Ollama models
   and the Whisper model cache. `restart: unless-stopped` everywhere.
3. **Configuration.** A production env file on the VM only (never committed), filled
   from `.env.example`:
   - `DATABASE_URL` and the Supabase URL and keys of the cloud project.
   - `CORS_ORIGINS` = the Vercel URL.
   - `INGEST_PUBLIC_URL` = `wss://<host>/...` (browsers need `wss://` on an HTTPS page).
   - `APP_ENV=production` and every secret freshly generated.
   - Document any new variable in `.env.example`.
4. **Web on Vercel.** Root directory `apps/web`, the pnpm workspace build, and the
   public API and ingest URLs as env vars. Check that the CSP in `src/proxy.ts`
   allows the API host (`connect-src`, including `wss:` for the ingest).
5. **Supabase cloud.** Create the project, run `make migrate` (Alembic) against it,
   apply the same Auth settings as `infra/supabase/config.toml` (no self-signup for
   teachers and admins, email confirmation, redirect URLs = the Vercel URL), set Brevo
   as custom SMTP, then create the first admin with `make seed-admin EMAIL=...`.
6. **Keep-alive.** A small scheduled GitHub Action (for example daily) so the Supabase
   project never pauses. It must cause a real database query: `/healthz` does not
   touch Postgres, so call an endpoint that does (or add a tiny `SELECT 1` readiness
   check). It must not need any secret
   in the repo beyond GitHub's encrypted secrets.
7. **Backups (free).** A nightly `pg_dump` from the VM to its own disk, keeping a few
   days. Supabase's free plan has no backups of its own.
8. **Security.** VM firewall (Oracle security list and `ufw`): only 22, 80 and 443
   open; SSH with keys only. Never expose Valkey, Ollama or Postgres ports.
9. **Docs.** Add the deployment steps to `docs/runbook.md` and write ADR 0031
   (free hosting choices and their limits). Update the privacy notice
   (`docs/pilot/privacy-notice.md`) with where data now lives.
10. **Check.** Lint, type-check and all tests pass locally and in CI. Then, online:
    sign in, create a course, upload a short recording and a PDF of slides, wait for
    the transcript and notes, publish, and read them as a student.

## Optional: faster AI with a free API

Only if the owner later wants speed. Groq has a free tier (Whisper and Llama models,
with rate limits, no card). It would need a new adapter behind the existing interfaces
in `ai/` (`BatchASR`, `Translator`, `LLMClient`), selected by config, with backing off on
HTTP 429. Lecture audio would then be sent to a third party: check its terms and update
the privacy notice first. Not needed for the free setup above.

## Rules that still apply

- Everything in "Non-negotiable rules" in `CLAUDE.md` (roles, authorization in
  `policy/`, audit log, no personal data or transcript text in logs, accessibility).
- Tests and CI keep using the fakes (`ASR_PROVIDER=replay`, `fake` translator and LLM);
  no test may need a network AI service.
- Never commit `.env` files, keys, or `infra/supabase/signing_keys.json`.
