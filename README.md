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

## Check

```bash
make lint typecheck test
```
