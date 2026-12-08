# 0019. Student live delivery with Redis Streams and authenticated SSE

- Status: accepted
- Date: 2026-12-08

## Context

Milestone F completes the student half of blueprint P3. Recorder WebSockets already
preserve audio and commit final transcript segments. Students need one-way delivery,
automatic reconnect, replay after interruptions and continued access control while a
stream stays open. The handoff explicitly requests a small SSE reader without adding
another client dependency. Translation remains a later milestone.

## Decision

- Ingest publishes `segment.partial`, `segment.final`, `status` and `gap` events to a
  per-lecture Redis Stream. Finals are published after their Postgres transaction
  commits. Partials are transient and never stored in Postgres.
- Redis holds at most 20,000 events per lecture by default, with a 24-hour expiry.
  Stream IDs are delivery cursors, distinct from transcript sequence numbers. Each
  viewer independently reads after its cursor; consumer groups must not divide lecture
  events among students. There is no unbounded per-viewer application queue.
- Redis publication is bounded in time. A broker outage cannot stop audio recording or
  archival. Postgres remains authoritative and periodic transcript reconciliation heals
  a committed final whose Redis append failed, including failures too brief for the
  API reader to observe directly.
- A source-status projection records the current recorder's state. Its session identity
  and start time prevent a draining old session from overwriting its successor. A new
  viewer can therefore distinguish a live microphone from a disconnected recorder.
- `GET /api/v1/lectures/{lecture_id}/live` checks the existing course policy and returns
  `text/event-stream`. The bearer token goes in an Authorization header; tokens never
  appear in a URL. `Last-Event-ID` resumes a retained Redis cursor.
- First connection, missing/trimmed cursor and broker recovery produce a snapshot of
  the current/latest recording and the last 200 durable finals. The snapshot cursor is
  taken before the database read, so concurrent finals may repeat but cannot fall into
  a snapshot/replay gap. Clients deduplicate and sort finals by transcript sequence.
- Snapshot state includes the source status. Event payloads identify the recording so
  delayed events from an earlier session do not replace the new session's status or
  partial. Timestamps remain relative to each recording's start.
- A heartbeat is emitted about every 15 seconds. The API releases the request database
  session before streaming; short sessions recheck account, roles, membership, archive
  and logout state periodically without using the role cache. Token expiry ends the
  stream. Disconnect and cancellation release blocked reads promptly.
- The web reader uses the generated API client with `parseAs: "stream"`, preserving
  its bearer/refresh middleware. Its own small parser handles chunk boundaries, UTF-8,
  SSE comments and multiline data. Reconnect uses bounded backoff and the last delivered
  cursor; permanent authorization failures stop rather than retrying indefinitely.
- Database catch-up uses `live/state?after_seq=` in pages of 500. A reconnect snapshot
  cannot advance the previous catch-up frontier past missing earlier segments. Fresh
  viewers intentionally begin with the recent snapshot rather than loading an entire
  multi-hour transcript immediately.
- The student page labels text as unreviewed and explicitly identifies replay demo
  text. It separates source interruption from the viewer's connection failure, offers
  font/spacing controls, follows new lines only at the bottom, and offers Jump to live.
  Screen-reader announcements contain final text only and are throttled to one update
  per five seconds. Account changes abort the previous authenticated reader; routine
  token refresh for the same account preserves the reader and reading state. The JWT
  subject is used only to partition UI state, never to authorize a request.

## Consequences

Multiple API instances can serve the same lecture through Redis without additional
recognition work. Redis loss affects immediate delivery, while snapshots and database
catch-up preserve the durable transcript. Access changes close an existing connection
at the next periodic check; new requests are checked immediately.

The load CLI exercises real concurrent authenticated streams and reports connection
success, unique final delivery and Redis-to-viewer latency without printing text or
credentials. This latency excludes speech recognition and translation. Real iPhone
capture and model accuracy/latency still require device and hardware evaluation. Viewer
counts, translations, final transcript review and publication remain later work.
