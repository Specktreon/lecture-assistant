# 0006. Generated API client and drift check

- Status: accepted
- Date: 2026-12-03

## Context

The kickoff forbids hand-written fetch calls to our API; the web app must use a client generated
from the FastAPI OpenAPI schema.

## Decision

- `apps/api/scripts/export_openapi.py` builds the `api` app with placeholder settings and writes
  `packages/api-client/openapi.json`, without starting a server or needing a database.
- `openapi-typescript` turns it into `src/schema.d.ts` (formatted with Prettier). `openapi-fetch`
  provides the runtime; `createApiClient(baseUrl)` is the only entry point.
- Both generated files are committed. `make gen-client` regenerates them; CI runs it and fails on
  any diff, so the client can never lag the backend.
- Routes set explicit `operation_id`s (e.g. `getHealth`) so the schema stays stable and readable.
- `/healthz` is served at the root (not under `/api/v1`) for uptime checks, and is included in the
  schema so the web app can call it through the client.
- The web app consumes the package as TypeScript source (`transpilePackages`), so no build step.

## Consequences

Every backend schema change needs `make gen-client` in the same PR. Components take an optional
client prop so tests inject a client with a fake `fetch`.
