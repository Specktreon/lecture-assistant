# 0003. Configuration and secrets

- Status: accepted
- Date: 2026-12-03

## Context

The kickoff requires every config value to come from environment variables, documented in
`.env.example`, with no secrets in git.

## Decision

- Backend settings are one frozen `pydantic-settings` class, `core/config.Settings`. Required
  values (`DATABASE_URL`, `REDIS_URL`) have no default, so a missing value fails at process start.
  URLs are validated for the right scheme (`postgresql+asyncpg://`, `redis://`).
- Real environment variables win over the repo-root `.env`, which exists only for local runs.
  Containers and CI pass real variables.
- The web app reads the same root `.env` (loaded in `next.config.ts` with Node's
  `process.loadEnvFile`, which never overrides variables already set). Browser-visible values use
  the `NEXT_PUBLIC_` prefix and are read by literal name in `src/lib/env.ts`, which throws if they
  are missing.
- Tests never read a developer's `.env`: they build `Settings(_env_file=None, ...)` explicitly.
- `.env` and `.env.*` (except `.env.example`) are git-ignored; gitleaks runs in pre-commit and CI.

## Consequences

One file to edit locally. Adding a setting means touching `Settings`, `.env.example` and, if the
browser needs it, `src/lib/env.ts`.
