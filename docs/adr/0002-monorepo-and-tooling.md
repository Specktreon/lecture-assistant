# 0002. Monorepo layout and tooling

- Status: accepted
- Date: 2026-12-03

## Context

One Next.js app, one Python backend, a generated TypeScript client and throwaway spikes must live
together, with one CI and one `make` entry point.

## Decision

- **pnpm workspaces** for JS (`apps/web`, `packages/*`), **uv** for Python (`apps/api` is a uv
  project with a committed `uv.lock`). The Python project is not a pnpm workspace member.
- **Node 26 LTS** (`.nvmrc`), **Python 3.12** (`apps/api/.python-version`).
- **TypeScript pinned to 5.9.** TypeScript 7 (native compiler) is out, but typescript-eslint and
  openapi-typescript do not support it yet (peer ranges `<6.1` and `^5`).
- **ESLint pinned to 9.39.** `eslint-config-next` 16 pulls `eslint-plugin-react`, `-import` and
  `-jsx-a11y`, which do not yet declare support for ESLint 10. Revisit when they do.
- pnpm's default supply-chain policy stays on: install scripts are blocked except where
  `pnpm-workspace.yaml` `allowBuilds` says otherwise, and versions younger than pnpm's minimum
  release age are not installed. We pin exact versions and pick an older release rather than
  adding release-age exceptions.
- Exact versions in `package.json`; compatible ranges in `pyproject.toml` with `uv.lock` as the
  pin.
- Quality gates: ruff (lint + format), mypy strict (with the pydantic plugin) on `src`, `tests`,
  `scripts`, `migrations`; ESLint (next core-web-vitals + typescript), Prettier, `tsc --noEmit`.
- pre-commit runs the same checks plus gitleaks; CI runs everything again.

## Consequences

Two package managers, but each is the standard for its language. Version pins mean deliberate
upgrade PRs (ESLint 10, TypeScript 7) instead of surprise breakage.
