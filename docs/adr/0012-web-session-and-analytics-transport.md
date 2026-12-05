# 0012. Web session storage and analytics transport

- Status: accepted
- Date: 2026-12-05

## Context

Because auth goes through our API (ADR 0011), the web app must keep the Supabase tokens
itself. The blueprint (section 11) says the analytics SDK flushes every 10 s or on page
hide with `navigator.sendBeacon` to `POST /api/v1/events`. `sendBeacon` cannot set an
`Authorization` header, and a JSON body would trigger a CORS preflight, which beacons do
not perform.

## Decision

- **Tokens in `localStorage`** (`lecture-assistant.session`), behind a small external
  store read with `useSyncExternalStore`, so every tab follows sign-in and sign-out. The
  openapi-fetch middleware adds the bearer token, refreshes it 60 s before expiry (one
  refresh at a time) and clears the session on a 401.
- Email links (verify, reset, invite) carry the session in the URL fragment. Pages read it
  once and remove it from the address bar with `history.replaceState`.
- **Analytics:** the SDK posts batches of up to 50 to `POST /api/v1/events` with the
  normal client. On page hide it uses `sendBeacon` to a second endpoint,
  `POST /api/v1/events/beacon`, whose `text/plain` body is
  `{"access_token": …, "events": […]}` (max 64 kB). The token is verified before any event
  is parsed; both endpoints share validation, idempotency (`event_id`) and the 60/min per
  user limit.

## Consequences

- `localStorage` tokens can be read by any script running on our origin, so an XSS bug
  would leak a session. Mitigations: React escaping, no `dangerouslySetInnerHTML`, short
  access tokens (1 h) with rotating refresh tokens, and a strict Content Security Policy
  when we deploy. Revisit HttpOnly cookies through a backend-for-frontend if the threat
  model changes.
- No cookies means no CSRF surface.
- The beacon endpoint is a deviation from the blueprint's single `/events` path; the
  contract is otherwise the same.
