# 0007. Local development environment

- Status: accepted
- Date: 2026-12-03

## Context

The kickoff asks for one `make dev` that starts Supabase (Postgres, Auth, Storage), Redis, the
three backend processes and the Next.js dev server. The first developer machine is Windows.

## Decision

- **WSL2 is the supported Windows setup** (Ubuntu, Docker Desktop with the WSL2 backend, repo
  cloned inside the WSL filesystem). Native Windows lacks `make`, and Supabase CLI plus bind-mount
  file watching are slow or unreliable there. CI runs on Linux too.
- **Supabase CLI** runs its own containers: `supabase start --workdir infra` with
  `infra/supabase/config.toml`. `infra/supabase/migrations` stays empty: Alembic owns `public`.
- **Postgres 17, not 16 (deviation from the blueprint).** Supabase offers Postgres 15 and 17; 16 is
  not available locally or hosted. 17 is the closest supported version; nothing in the blueprint
  depends on a 16-only feature.
- **Valkey 8** (`valkey/valkey:8-alpine`) is the Redis-compatible server, as the blueprint names it.
- **docker compose** (`infra/docker-compose.yml`) runs `redis`, `api` (:8000), `ingest` (:8001)
  and `worker` from one image (`apps/api/Dockerfile`), with `src` mounted read-only and
  uvicorn/arq reload. They reach Supabase Postgres via `host.docker.internal:54322`.
- The web app runs on the host (`pnpm dev`, :3000) for fast refresh.
- `/healthz` is liveness only: it does not check Postgres or Redis.

## Consequences

Windows developers must install WSL2 once. `make dev` blocks on the web dev server; `make stop`
shuts down the containers and Supabase.
