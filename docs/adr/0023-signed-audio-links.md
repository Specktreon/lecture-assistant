# 0023. Recording playback through signed, short-lived links

- Status: accepted
- Date: 2026-12-08

## Context

The review screen plays the recording from any line. An HTML `<audio>` element cannot
send the bearer token, and the browser must not read storage directly (blueprint
rule 3). Seeking needs HTTP Range support.

## Decision

- `getTranscript` gives course staff, for each assembled recording, a path
  `/api/v1/audio/{recording_id}.{expires}.{signature}`. The signature is an HMAC-SHA256
  of the id and expiry keyed with `HASH_SALT`; links live `AUDIO_LINK_SECONDS`
  (default one hour). The review page refetches the transcript, so links renew.
- `GET /api/v1/audio/{token}` is public in the authorization matrix: the signed token
  is the authorization. Invalid, expired or deleted recordings answer 404. The file is
  served by Starlette's `FileResponse`, which handles Range requests (206).
- Students do not receive audio links in this milestone.

## Consequences

- No new dependency, no cookie session. A leaked link exposes one recording until it
  expires; links are never logged with their token (the request log keeps the path
  template only) and are issued only to course staff.
- Moving audio to an object store later swaps the file response for a redirect to a
  signed object URL; the API contract stays the same.
