# 0017. Local audio storage behind an interface

- Status: accepted
- Date: 2026-12-08

## Context

The blueprint calls for archived audio independent of live speech recognition. The
owner requested free local operation for Milestone E. A filesystem adapter avoids
introducing a hosted account while preserving a path to private object storage.

## Decision

- `AudioStore` exposes asynchronous `put(path, bytes)` and `get(path)` operations.
  `LocalAudioStore` is the current implementation; callers do not depend on disk paths.
- Numbered PCM frames are spooled under `INGEST_SPOOL_DIR`. Complete contiguous
  30-second chunks are written as mono 16 kHz PCM16 WAV files under `AUDIO_STORE_DIR`.
  Stop also archives incomplete chunks, substituting silence for missing frames and
  recording the gaps explicitly.
- An `audio_chunks` row records the sequence range, storage key, checksum and missing
  frame count. A chunk is not considered archived before its file and row are saved.
  Files are replaced atomically; storage keys cannot escape the configured directory.
- Spool chunks are deleted only once archival and the recognition recovery cursor make
  deletion safe. The received-frame index survives process restarts.
- Docker runs as an unprivileged user with an owned data directory and a named volume
  shared by the backend processes. Ordinary container recreation and `make stop` retain
  that volume. Host execution uses the two environment-configured local directories.
- The optional Whisper dependencies are installed in Docker only when explicitly
  requested at build time; replay remains the small default image.

## Consequences

Local recording has no storage service bill. The named volume must be backed up with the
database; deleting volumes deliberately deletes recordings. Ingest recovery requires
the same durable data mount, and multiple ingest replicas need session affinity and
shared storage before deployment. An object-storage adapter, retention jobs, signed
playback URLs and assembled master recordings remain later work.
