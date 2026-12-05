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

## Check

```bash
make lint typecheck test
```

API tests need a Postgres 17 database: set `TEST_DATABASE_URL` (CI uses a service
container; without it, database tests are skipped locally).

End-to-end journeys (sign-up, invitation, access control, courses and lectures) need the local Supabase stack and
Redis running and a seeded admin:

```bash
E2E_ADMIN_EMAIL=admin@example.com E2E_ADMIN_PASSWORD=... pnpm --filter @lecture-assistant/web e2e
```
