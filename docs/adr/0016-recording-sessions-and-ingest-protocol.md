# 0016. Recording sessions and the ingest protocol

- Status: accepted
- Date: 2026-12-08

## Context

Milestone E implements the recorder half of blueprint P3. A phone can disconnect or
reload during a lecture, and recognition must never be a prerequisite for preserving
audio. The production protocol builds on the recorder spike (ADR 0010). Student SSE
delivery remains Milestone F.

## Decision

- Course staff create a recording through the API after explicitly confirming the
  recording notice. A lecture has at most one open session (`live` or `paused`).
  Recording controls are authorized through the same course policy as lecture edits.
- The API returns a single-use ticket, valid for 60 seconds by default, and the public
  ingest URL. Only a ticket hash is stored. A renewed ticket is required on reconnect;
  bearer access tokens are never put in the WebSocket URL.
- The recorder connects to `/ws/v1/record/{session_id}?ticket=...`. Each binary message
  contains a four-byte unsigned big-endian sequence number followed by 3,200 bytes of
  little-endian PCM16: 100 ms of 16 kHz mono audio. Sequence numbers start at zero.
- `hello_ack {next_seq, status}` supplies the authoritative resume cursor. Every second
  ingest acknowledges the highest contiguous frame. Duplicate frames are harmless;
  out-of-order frames are retained until earlier frames arrive.
- The browser commits frames to IndexedDB before sending them and deletes them only
  after acknowledgement. Writes, reconnect replay and stop are ordered so that a stop
  cannot overtake audio waiting for storage or transmission. On reload, recording is
  offered explicitly; the next sequence is recovered from both server and local data.
- Ingest writes numbered frames to an on-disk spool, tracks received sequence numbers,
  and independently archives 30-second chunks. Startup reconstructs unfinished sessions
  from Postgres and the spool. Recognition runs separately and restarts from the last
  saved final sentence after failure.
- Partials are transient; finals are immutable transcript segments. Transcript creation
  and sequence allocation use database locks, including when a previous session is
  still finishing while a new one starts.
- Pause and resume use audited API controls. The browser stops new capture while
  paused; already buffered audio can still be uploaded. Paused wall time is not inserted
  as captured audio. Backgrounding, muted/ended microphone tracks and capture deficits
  are surfaced to the teacher, with missing capture ranges reported to ingest.
- Normal stop first ends capture, sends all buffered frames, then sends
  `stop {last_seq}`. `stopped {duration_ms, gaps}` confirms archival completion. The
  API stop is an explicit fallback that may leave unsent browser audio behind; its UI
  must not promise that this audio was saved. Stop and capture-gap controls have bounded
  sequence/time values, consistent with the maximum one-day recording length.
- Close codes distinguish bad tickets (4401), replaced recorders (4409), ended sessions
  (4410), and malformed protocol messages (4400). A replaced recorder must stop rather
  than repeatedly taking the connection back.

## Consequences

The phone can survive transient network loss and reload without discarding acknowledged
or buffered audio. The recorder remains foreground-only: wake lock is best effort, and
real iPhone interruption/soak testing is still required. Tickets in URLs require access
logging to stay disabled on ingest. Post-lecture master assembly and student fan-out are
separate later milestones.
