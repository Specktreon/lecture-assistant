# Security review (Milestone K)

Date: 2026-12-09. Scope: the API, ingest, worker and web app as built in Milestones
A–K, for a pilot with 1–3 courses. Method: a checklist based on the OWASP ASVS 4
level 1 areas, checked against the code and the automated tests named below. "Test"
means a test in CI enforces it.

## Results

| Area           | Check                                                                                                                                             | Status        | Evidence                                                              |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- | ------------- | --------------------------------------------------------------------- |
| Authentication | Passwords and sessions handled by Supabase Auth; the API never stores passwords                                                                   | OK            | `auth/provider.py`                                                    |
|                | Sign-in, sign-up, reset and account deletion are rate limited per hashed IP                                                                       | OK, test      | `AUTH_RATE_LIMIT_PER_MINUTE`, `test_auth_api.py`                      |
|                | Teachers and admins cannot self-register; first admin by `make seed-admin`                                                                        | OK, test      | ADR 0011, `test_admin_api.py`                                         |
|                | Disabled accounts are refused on every request                                                                                                    | OK, test      | `auth/deps.py`, authorization matrix                                  |
|                | Account deletion re-checks the password; an old token cannot recreate the profile                                                                 | OK, test      | `test_privacy.py`                                                     |
| Authorization  | Deny by default; one policy module; roles read from `user_roles`, never token claims                                                              | OK, test      | `policy/`, `test_policy.py`                                           |
|                | Every endpoint declared in the authorization matrix (anonymous, disabled, student, teacher, admin, and 13 course relations)                       | OK, test      | `test_authz_matrix.py`                                                |
|                | Course resources answer 404 to outsiders                                                                                                          | OK, test      | course matrix                                                         |
|                | Teacher analytics withhold groups under 5                                                                                                         | OK, test      | `test_course_analytics.py`                                            |
| Session tokens | Bearer tokens in localStorage (ADR 0012); no cookies, so no CSRF surface                                                                          | Accepted risk | mitigated by the nonce CSP below                                      |
|                | Recorder WebSocket uses single-use 60 s tickets, never the bearer token in a URL                                                                  | OK, test      | ADR 0016, `test_recorder_ws.py`                                       |
|                | Audio links are HMAC-signed and expire                                                                                                            | OK, test      | ADR 0023, `test_transcripts_api.py`                                   |
| Input handling | Pydantic validation on every body and query; unknown analytics properties dropped                                                                 | OK, test      | `test_event_registry.py`                                              |
|                | SQL through SQLAlchemy parameters; composed SQL only from constants (`noqa: S608` marked)                                                         | OK            | `analytics/rollup.py`                                                 |
|                | Error bodies are RFC 9457 problems and never echo input                                                                                           | OK, test      | `test_errors.py`                                                      |
|                | Audio store paths cannot escape their root                                                                                                        | OK            | `LocalAudioStore._file`                                               |
| Browser        | CSP with a per-request nonce, `strict-dynamic`, no `unsafe-inline` scripts; connections only to the API and ingest                                | OK, test      | `src/proxy.ts`, `security-headers.test.ts`, E2E on a production build |
|                | `nosniff`, `X-Frame-Options: DENY`, referrer policy, permissions policy (microphone only), HSTS in production                                     | OK, test      | `next.config.ts`, `test_request_context.py`, `test_health.py`         |
|                | No `dangerouslySetInnerHTML`; React escapes all text, including AI output                                                                         | OK            | code search                                                           |
| API            | CORS limited to configured origins, no credentials                                                                                                | OK, test      | `test_request_context.py`                                             |
|                | API responses `no-store`; deny-all CSP; docs and OpenAPI off in production                                                                        | OK, test      | `core/middleware.py`, `test_health.py`                                |
| Data           | Browser never queries Postgres; RLS deny-all for Supabase public roles                                                                            | OK, test      | `test_migrations.py`                                                  |
|                | Privileged writes audited in the same transaction; log is append-only                                                                             | OK, test      | `audit_log` trigger                                                   |
|                | Logs carry ids, never audio, transcript text, email, name or IP                                                                                   | OK, test      | `test_logging.py`                                                     |
|                | Retention: audio after 90 days, raw events after 13 months; export and erasure per user                                                           | OK, test      | ADR 0029, `test_retention.py`, `test_privacy.py`                      |
| Secrets        | All configuration from env vars documented in `.env.example`; secret scan in CI                                                                   | OK            | CI "Secret scan"                                                      |
| Dependencies   | `pnpm audit --prod`: no known vulnerabilities (2026-12-09)                                                                                        | OK            | run before release                                                    |
|                | `pip-audit` on the locked API requirements: no known vulnerabilities (2026-12-09)                                                                 | OK            | run before release                                                    |
| AI             | Models run locally (no data leaves the server); prompts cite transcript lines and a fact check flags unsupported items before a teacher publishes | OK            | ADRs 0024, 0026                                                       |

## Accepted risks and follow-ups

1. **Tokens in localStorage.** An XSS would expose them. The nonce CSP blocks injected
   scripts; moving to HTTP-only cookies would need CSRF protection and a same-site
   API. Revisit before any wider rollout.
2. **Styles allow `'unsafe-inline'`** (Tailwind and Radix set inline styles). Style
   injection cannot run script under this CSP.
3. **One API process assumed for the pilot.** The 60-second role cache is per process;
   with several processes, a role change or account deletion takes up to a minute to
   apply everywhere.
4. **No external penetration test.** Before going beyond the pilot, have the
   university's security team test a staging deployment.
5. **Backups** depend on the hosting set-up; see `docs/runbook.md`.

## How to repeat

```
pnpm audit --prod
uv --directory apps/api export --no-hashes --no-dev --format requirements-txt > req.txt
uvx --python 3.12 pip-audit -r req.txt --no-deps   # drop the local package line first
make test && pnpm --filter @lecture-assistant/web e2e
```
