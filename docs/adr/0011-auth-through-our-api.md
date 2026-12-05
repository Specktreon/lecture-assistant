# 0011. Authentication through our API, Supabase Auth behind it

- Status: accepted
- Date: 2026-12-05

## Context

The blueprint (section 5) chooses Supabase Auth and says roles live in `user_roles`, never
in token claims. It does not say whether the browser talks to Supabase Auth directly
(supabase-js) or through FastAPI. Non-negotiable rule 3 says all data goes through FastAPI,
and the kickoff asks for audited, rate-limited auth with analytics events
(`auth.login_succeeded`, `auth.login_failed` with a salted email hash).

## Decision

- **The browser only calls our API.** `/api/v1/auth/{signup,login,refresh,logout}`,
  `/auth/password/{forgot,reset}` and `/invitations/accept` call the Supabase Auth (GoTrue)
  REST API from the server with `httpx` (`auth/provider.py`). No supabase-js in the web
  app, so no Supabase key in the bundle.
- **Tokens:** Supabase issues the access and refresh tokens. The API verifies access
  tokens itself with the JWKS (`/auth/v1/.well-known/jwks.json`, cached 10 min, refetched
  on an unknown `kid`), asymmetric algorithms only (ES256, RS256, EdDSA), audience
  `authenticated`, issuer `{SUPABASE_PUBLIC_URL or SUPABASE_URL}/auth/v1`. Local Supabase
  signs with an ES256 key from `infra/supabase/gen-signing-key.sh` (git-ignored).
- **Profiles:** the `users` row is created on the first verified request (`provision_user`):
  verified sign-up gets the `student` role; an email with a pending invitation gets no role
  until the invitation is accepted. Students cannot get staff roles any other way.
- **Roles** are read from `user_roles` per request with a per-process cache
  (`ROLES_CACHE_SECONDS`, default 60). Admin role changes invalidate the cache of the API
  instance that made them; other instances catch up within the TTL.
- **Invitations:** the admin endpoint stores an `invitations` row (SHA-256 of a random
  token, role, expiry `INVITATION_TTL_DAYS`) and calls GoTrue `/invite` with
  `redirect_to={APP_BASE_URL}/accept-invite?token=…`. Accepting checks the token, expiry,
  single use and that the signed-in email matches, then sets the password and grants the
  role in one audited transaction.
- **Disabling** a user sets `users.status` (checked on every request) and bans the account
  in GoTrue so refresh tokens stop working too.
- **First admin:** `make seed-admin EMAIL=…` invites by email; with `SEED_ADMIN_PASSWORD`
  set (local demo, E2E) it creates a verified account directly.
- `httpx` request logging is set to WARNING: its INFO lines contain URLs with tokens.

## Consequences

- One place for rate limits (10/min per hashed IP), audit and analytics on auth.
- Our API is on the login path: if it is down, nobody can sign in (it is down for every
  other feature anyway).
- Some GoTrue details (error codes, `ban_duration`, signing-key file format) were coded
  from the docs and source; the E2E job against the real local stack is the check.
- Switching to SSO later (Keycloak in front, blueprint) changes `auth/provider.py` and the
  JWKS URL, not the `users`/`user_roles` model.
