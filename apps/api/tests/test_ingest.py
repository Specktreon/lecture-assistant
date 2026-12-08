"""The ingest runtime under faults: resent, duplicate, out-of-order and lost frames,
an ingest restart, and a failing ASR. No audio may be lost and no sentence duplicated."""

import asyncio
import os
import random
import struct
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.ai.asr import FRAME_BYTES, AsrEvent, AsrStream
from lecture_assistant.ai.replay import ReplayASR
from lecture_assistant.live.events import MemoryEventBroker, RedisEventBroker
from lecture_assistant.live.ingest import IngestDeps, IngestSession
from lecture_assistant.live.models import AudioChunk, RecordingSession
from lecture_assistant.live.recorder_ws import IngestRegistry
from lecture_assistant.live.spool import MAX_SEQ
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.transcripts.models import TranscriptSegment
from tests.conftest import MakeUser
from tests.courses_support import World
from tests.helpers import audit
from tests.live_support import SCRIPT, frame, recording, start

WAV_HEADER = 44


def level_frame(seq: int) -> bytes:
    """Each frame carries its own number as the sample value: order is checkable."""
    return frame(seq, level=seq % 30000 + 1)


class FlakyASR:
    """Replay recognition whose streams fail on chosen feed calls (counted globally)."""

    name = "flaky"

    def __init__(self, fail_on: set[int] | None = None, always: bool = False) -> None:
        self.inner = ReplayASR(SCRIPT)
        self.fail_on = fail_on or set()
        self.always = always
        self.calls = 0

    def open(self, *, language: str, offset_ms: int) -> AsrStream:
        stream = self.inner.open(language=language, offset_ms=offset_ms)
        outer = self

        class Stream:
            async def feed(self, pcm: bytes) -> list[AsrEvent]:
                outer.calls += 1
                if outer.always or outer.calls in outer.fail_on:
                    raise RuntimeError("asr down")
                return await stream.feed(pcm)

            async def flush(self) -> list[AsrEvent]:
                return await stream.flush()

            async def aclose(self) -> None:
                await stream.aclose()

        return Stream()


@pytest.fixture
def deps(app: FastAPI, tmp_path: Path) -> IngestDeps:
    return IngestDeps(
        sessionmaker=app.state.sessionmaker,
        store=LocalAudioStore(tmp_path / "audio"),
        asr=ReplayASR(SCRIPT),
        spool_dir=tmp_path / "spool",
        drain_seconds=5,
    )


async def open_runtime(
    client: httpx.AsyncClient, make_user: MakeUser, deps: IngestDeps
) -> tuple[World, IngestSession]:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    runtime = await IngestSession.load(uuid.UUID(ticket["session"]["id"]), deps)
    assert runtime is not None
    return w, runtime


async def feed(runtime: IngestSession, seqs: list[int]) -> None:
    for seq in seqs:
        await runtime.add_frame(seq, level_frame(seq))


async def recognised(runtime: IngestSession) -> None:
    await runtime._until(lambda: runtime.asr_cursor > runtime.spool.contiguous, 5)


async def segments(db: AsyncSession) -> list[TranscriptSegment]:
    query = select(TranscriptSegment).order_by(TranscriptSegment.seq)
    return list(await db.scalars(query.execution_options(populate_existing=True)))


async def archived_pcm(db: AsyncSession, deps: IngestDeps, session_id: uuid.UUID) -> bytes:
    rows = await db.scalars(
        select(AudioChunk).where(AudioChunk.session_id == session_id).order_by(AudioChunk.seq_from)
    )
    out = b""
    for row in rows:
        out += (await deps.store.get(row.storage_path))[WAV_HEADER:]
    return out


def expected_pcm(last_seq: int, missing: set[int] | None = None) -> bytes:
    gone = missing or set()
    return b"".join(
        bytes(FRAME_BYTES) if seq in gone else level_frame(seq) for seq in range(last_seq + 1)
    )


async def test_frames_become_sentences_and_archived_chunks(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    _w, runtime = await open_runtime(client, make_user, deps)
    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    runtime.send = send
    await feed(runtime, list(range(320)))  # 32 s
    await recognised(runtime)

    first = await db.scalar(select(AudioChunk).where(AudioChunk.seq_from == 0))
    assert first is not None  # the first 30 s were archived while recording
    assert first.seq_to == 299
    assert first.missing_frames == 0
    stopped = await runtime.finish(319, via_recorder=True)

    assert stopped == {"type": "stopped", "duration_ms": 32_000, "gaps": []}
    texts = [s.text for s in await segments(db)]
    assert texts == [line.text for line in SCRIPT]
    assert [m["seq"] for m in sent if m["type"] == "final"] == list(range(20))
    assert any(m["type"] == "partial" for m in sent)
    assert await archived_pcm(db, deps, runtime.session_id) == expected_pcm(319)
    row = await db.get(RecordingSession, runtime.session_id, populate_existing=True)
    assert row is not None
    assert (row.status, row.duration_ms, row.last_seq) == ("ended", 32_000, 319)
    assert row.ended_at is not None
    assert row.ticket_hash is None
    (entry,) = await audit(db, "recording.stopped")
    assert entry.after is not None
    assert entry.after["via"] == "recorder"
    assert not (deps.spool_dir / str(runtime.session_id)).exists()  # spool cleaned up


async def test_duplicate_and_out_of_order_frames(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    _w, runtime = await open_runtime(client, make_user, deps)
    order = list(range(250))
    random.Random(7).shuffle(order)  # noqa: S311 - test data
    resent = order[:80] + order + order[100:150]  # a reconnect resends unacked frames

    await feed(runtime, resent)
    await recognised(runtime)
    await runtime.finish(249, via_recorder=True)

    texts = [s.text for s in await segments(db)]
    assert texts == [line.text for line in SCRIPT]
    assert len(set(texts)) == len(texts)
    assert await archived_pcm(db, deps, runtime.session_id) == expected_pcm(249)


async def test_lost_frames_become_gaps(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    _w, runtime = await open_runtime(client, make_user, deps)
    lost = set(range(50, 60))
    await feed(runtime, [s for s in range(120) if s not in lost])
    runtime.record_capture_gap(9_000, 9_500)
    runtime.record_capture_gap(5, 1)  # nonsense is ignored

    stopped = await runtime.finish(119, via_recorder=True)

    assert stopped["gaps"] == [
        {"from_ms": 5_000, "to_ms": 6_000, "kind": "network"},
        {"from_ms": 9_000, "to_ms": 9_500, "kind": "capture"},
    ]
    chunk = await db.scalar(select(AudioChunk))
    assert chunk is not None
    assert chunk.missing_frames == 10
    assert await archived_pcm(db, deps, runtime.session_id) == expected_pcm(119, lost)
    # Recognition went on across the hole (it reads as silence).
    assert len(await segments(db)) == 12


async def test_stop_waits_for_resent_frames(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    _w, runtime = await open_runtime(client, make_user, deps)
    await feed(runtime, list(range(40)))

    async def late() -> None:
        await feed(runtime, list(range(40, 60)))

    waiting = runtime.wait_for_frames(59, 5)
    await asyncio.gather(waiting, late())
    stopped = await runtime.finish(59, via_recorder=True)

    assert stopped["gaps"] == []
    assert stopped["duration_ms"] == 6_000


async def test_ingest_restart_resumes_without_loss_or_duplicates(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    _w, runtime = await open_runtime(client, make_user, deps)
    await feed(runtime, list(range(155)))  # in the middle of sentence 16
    await recognised(runtime)
    await runtime.tick()
    await runtime.close()  # the process dies: nothing is finished

    restarted = await IngestSession.load(runtime.session_id, deps)
    assert restarted is not None
    assert restarted.spool.contiguous == 154  # the spool survived
    assert restarted.next_segment_seq == 15
    # The phone reconnects and resends everything after the last ack, and more.
    await feed(restarted, list(range(140, 320)))
    await recognised(restarted)
    await restarted.finish(319, via_recorder=True)

    found = await segments(db)
    assert [s.text for s in found] == [line.text for line in SCRIPT]
    assert [s.seq for s in found] == list(range(20))
    assert await archived_pcm(db, deps, runtime.session_id) == expected_pcm(319)


async def test_asr_failure_reconnects_without_duplicates(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    deps.asr = FlakyASR(fail_on={7})
    _w, runtime = await open_runtime(client, make_user, deps)
    warnings: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "warning":
            warnings.append(message)

    runtime.send = send
    await feed(runtime, list(range(200)))
    await recognised(runtime)
    await runtime.finish(199, via_recorder=True)

    assert warnings == [{"type": "warning", "code": "asr_reconnecting"}]
    texts = [s.text for s in await segments(db)]
    assert texts == [line.text for line in SCRIPT]


async def test_archiving_never_depends_on_asr(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    deps.asr = FlakyASR(always=True)
    deps.drain_seconds = 0.2
    _w, runtime = await open_runtime(client, make_user, deps)

    await feed(runtime, list(range(330)))
    stopped = await runtime.finish(329, via_recorder=True)

    assert stopped["duration_ms"] == 33_000
    assert await segments(db) == []
    assert await archived_pcm(db, deps, runtime.session_id) == expected_pcm(329)


async def test_api_stop_and_pause_reach_the_runtime(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    w, runtime = await open_runtime(client, make_user, deps)
    base = f"/api/v1/recording-sessions/{runtime.session_id}"
    await feed(runtime, list(range(25)))  # sentence 3 half spoken

    await client.post(f"{base}/pause", headers=w.teacher.headers)
    await recognised(runtime)
    assert await runtime.tick() == "paused"
    # Pausing ends the sentence in progress, so the text shows up at once.
    assert [s.text for s in await segments(db)][-1].startswith("Phrase numéro 3")

    await client.post(f"{base}/stop", headers=w.teacher.headers)
    assert await runtime.tick() == "ended"
    stopped = await runtime.finish(None, via_recorder=False)

    assert stopped["duration_ms"] == 2_500
    assert len(await audit(db, "recording.stopped")) == 1  # only the API's
    assert await IngestSession.load(runtime.session_id, deps) is None


async def test_bad_frames_are_rejected(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    _w, runtime = await open_runtime(client, make_user, deps)

    with pytest.raises(ValueError, match="bad frame"):
        await runtime.add_frame(0, b"short")
    with pytest.raises(ValueError, match="bad frame"):
        await runtime.add_frame(-1, frame(0))
    await runtime.close()


async def test_old_and_new_recordings_keep_both_final_sentences(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    w, first = await open_runtime(client, make_user, deps)
    stopped = await client.post(
        f"/api/v1/recording-sessions/{first.session_id}/stop", headers=w.teacher.headers
    )
    assert stopped.status_code == 200
    restarted = await start(client, w.teacher, str(first.lecture_id))
    assert restarted.status_code == 201
    second = await IngestSession.load(uuid.UUID(restarted.json()["session"]["id"]), deps)
    assert second is not None
    try:
        # Both runtimes loaded before either final existed. The previous recording
        # may still be draining when its successor starts producing text.
        await asyncio.gather(
            first._handle([AsrEvent(True, "Previous recording", 0, 900)]),
            second._handle([AsrEvent(True, "New recording", 0, 900)]),
        )

        found = await segments(db)
        assert [segment.seq for segment in found] == [0, 1]
        assert {segment.text for segment in found} == {"Previous recording", "New recording"}
        assert {segment.recording_session_id for segment in found} == {
            first.session_id,
            second.session_id,
        }
        # A retry after the commit response was lost keeps its original identity.
        await first._handle([AsrEvent(True, "Previous recording", 0, 900)])
        assert len(await segments(db)) == 2
    finally:
        await first.close()
        await second.close()


async def test_finishing_recording_cannot_create_a_second_runtime(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    class HeldASR:
        name = "held"

        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        def open(self, *, language: str, offset_ms: int) -> AsrStream:
            inner = ReplayASR(SCRIPT).open(language=language, offset_ms=offset_ms)
            outer = self

            class Stream:
                async def feed(self, pcm: bytes) -> list[AsrEvent]:
                    outer.started.set()
                    await outer.release.wait()
                    return await inner.feed(pcm)

                async def flush(self) -> list[AsrEvent]:
                    return await inner.flush()

                async def aclose(self) -> None:
                    await inner.aclose()

            return Stream()

    asr = HeldASR()
    deps.asr = asr
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    session_id = uuid.UUID(ticket["session"]["id"])
    registry = IngestRegistry(deps, tick_seconds=0.01)
    runtime = await registry.get(session_id)
    assert runtime is not None
    stopping: asyncio.Task[dict[str, Any]] | None = None
    try:
        await feed(runtime, list(range(10)))
        await asyncio.wait_for(asr.started.wait(), timeout=5)
        stopping = asyncio.create_task(runtime.finish(9, via_recorder=True))
        await asyncio.sleep(0)  # let finish start while the ASR remains held

        assert await registry.get(session_id) is None
        assert registry.sessions[session_id] is runtime
        # Let the supervisor observe the in-progress finish as well.
        await asyncio.sleep(0.03)
        assert registry.sessions[session_id] is runtime
        asr.release.set()
        stopped = await stopping
        assert stopped["duration_ms"] == 1000
        assert await archived_pcm(db, deps, session_id) == expected_pcm(9)
    finally:
        asr.release.set()
        if stopping is not None:
            await stopping
        await registry.close()


async def test_finish_rejects_an_unbounded_last_frame(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    _w, runtime = await open_runtime(client, make_user, deps)
    try:
        with pytest.raises(ValueError, match="bad last frame"):
            await runtime.finish(MAX_SEQ, via_recorder=True)
        assert not runtime.finished
        assert await db.scalar(select(AudioChunk.id)) is None
    finally:
        await runtime.close()


async def test_stop_waits_for_the_last_final_to_be_saved(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    deps: IngestDeps,
    *,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _w, runtime = await open_runtime(client, make_user, deps)
    saving, release = asyncio.Event(), asyncio.Event()
    original_handle = runtime._handle

    async def delayed_save(events: list[AsrEvent]) -> None:
        if any(event.final for event in events):
            saving.set()
            await release.wait()
        await original_handle(events)

    monkeypatch.setattr(runtime, "_handle", delayed_save)
    await feed(runtime, list(range(10)))
    await asyncio.wait_for(saving.wait(), timeout=5)
    stopping = asyncio.create_task(runtime.finish(9, via_recorder=True))
    try:
        await asyncio.sleep(0.03)  # recognition has finished; persistence is deliberately held
        assert not stopping.done()
        release.set()
        await stopping
        assert [segment.text for segment in await segments(db)] == [SCRIPT[0].text]
    finally:
        release.set()
        await stopping
        await runtime.close()


async def test_live_events_follow_commits_and_source_pause_stop_transitions(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    class ObservingBroker(MemoryEventBroker):
        committed: list[bool]

        def __init__(self) -> None:
            super().__init__()
            self.committed = []

        async def append(self, lecture_id: uuid.UUID, event: str, data: dict[str, Any]) -> str:
            if event == "segment.final":
                async with deps.sessionmaker() as observing:
                    saved = await observing.scalar(
                        select(TranscriptSegment.text).where(
                            TranscriptSegment.seq == data["seq"],
                            TranscriptSegment.recording_session_id == uuid.UUID(data["session_id"]),
                        )
                    )
                    self.committed.append(saved == data["text"])
            return await super().append(lecture_id, event, data)

    broker = ObservingBroker()
    deps.events = broker
    w, runtime = await open_runtime(client, make_user, deps)
    await runtime.source_connected(True)
    await feed(runtime, list(range(15)))
    await recognised(runtime)
    await runtime.source_connected(False)
    await runtime.source_connected(True)
    runtime.record_capture_gap(200, 300)
    await runtime.tick()
    await client.post(
        f"/api/v1/recording-sessions/{runtime.session_id}/pause", headers=w.teacher.headers
    )
    await runtime.tick()
    await runtime.finish(14, via_recorder=True)

    events = await broker.read(runtime.lecture_id, "0-0", block_ms=0)
    assert broker.committed
    assert all(broker.committed)
    assert {event.data["session_id"] for event in events} == {str(runtime.session_id)}
    assert [event.data["status"] for event in events if event.event == "status"] == [
        "live",
        "reconnecting_source",
        "live",
        "paused",
        "ended",
    ]
    finals = [event for event in events if event.event == "segment.final"]
    assert [event.data["seq"] for event in finals] == [0, 1]
    assert [event.data["text"] for event in finals] == [
        segment.text for segment in await segments(db)
    ]
    assert any(event.event == "segment.partial" for event in events)
    assert len([event for event in events if event.event == "gap"]) == 1
    # A retried committed interval doesn't append a second final event.
    await runtime._handle([AsrEvent(True, SCRIPT[0].text, 0, 900)])
    assert (
        len(
            [
                event
                for event in await broker.read(runtime.lecture_id, "0-0", block_ms=0)
                if event.event == "segment.final"
            ]
        )
        == 2
    )


async def test_hung_event_log_does_not_stop_recognition_or_archiving(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    deps: IngestDeps,
    *,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class HungBroker(MemoryEventBroker):
        calls = 0

        async def append(self, lecture_id: uuid.UUID, event: str, data: dict[str, Any]) -> str:
            self.calls += 1
            await asyncio.Event().wait()
            raise RuntimeError("unreachable private transcript")

    broker = HungBroker()
    deps.events = broker
    deps.publish_timeout_seconds = 0.01
    _w, runtime = await open_runtime(client, make_user, deps)
    async with asyncio.timeout(5):
        await feed(runtime, list(range(320)))
        await recognised(runtime)
        stopped = await runtime.finish(319, via_recorder=True)
    assert stopped["duration_ms"] == 32_000
    assert await archived_pcm(db, deps, runtime.session_id) == expected_pcm(319)
    assert len(await segments(db)) == len(SCRIPT)
    assert broker.calls == 1  # cooldown bounds cost even across many finals and stop
    assert "private transcript" not in caplog.text


async def test_source_projection_recovers_after_event_log_restart(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    broker = MemoryEventBroker()
    deps.events = broker
    _w, runtime = await open_runtime(client, make_user, deps)
    try:
        await runtime.source_connected(False)
        initial = await broker.source_status(runtime.lecture_id)
        assert initial is not None
        assert initial["status"] == "reconnecting_source"
        # A Redis restart loses the stream and projection; the runtime survives.
        replacement = MemoryEventBroker()
        deps.events = replacement
        runtime._published_status_at -= 16
        await runtime.tick()
        restored = await replacement.source_status(runtime.lecture_id)
        assert restored == initial
        # Repeated one-second ticks do not append an identical status every time.
        bounds = await replacement.bounds(runtime.lecture_id)
        await runtime.tick()
        assert await replacement.bounds(runtime.lecture_id) == bounds
    finally:
        await runtime.close()


async def test_source_projection_recovers_when_redis_keys_are_lost(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, deps: IngestDeps
) -> None:
    url = os.environ.get("TEST_REDIS_URL")
    if not url:
        pytest.skip("set TEST_REDIS_URL for Redis restart recovery")
    redis = Redis.from_url(url)
    prefix = f"test-restart:{uuid.uuid4()}"
    broker = RedisEventBroker(redis, prefix=prefix)
    deps.events = broker
    _w, runtime = await open_runtime(client, make_user, deps)
    key = f"{prefix}:{runtime.lecture_id}"
    try:
        await runtime.source_connected(False)
        initial = await broker.source_status(runtime.lecture_id)
        assert initial is not None
        assert initial["status"] == "reconnecting_source"
        await redis.delete(key, f"{key}:source")
        assert await broker.source_status(runtime.lecture_id) is None
        runtime._published_status_at -= 16
        await runtime.tick()
        assert await broker.source_status(runtime.lecture_id) == initial
    finally:
        await runtime.close()
        await redis.delete(key, f"{key}:source")
        await redis.aclose()


def test_level_frames_differ() -> None:
    assert level_frame(1) != level_frame(2)
    assert struct.unpack_from("<h", level_frame(5))[0] == 6
