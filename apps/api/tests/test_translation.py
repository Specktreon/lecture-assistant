"""Translation of live and final transcripts (Milestone H, ADRs 0024-0025)."""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.ai.replay import ReplayASR, ReplayBatchASR
from lecture_assistant.ai.translate import FakeTranslator, TranslationError
from lecture_assistant.jobs import service
from lecture_assistant.jobs.models import JobKind, ProcessingJob
from lecture_assistant.jobs.runner import JobDeps, run_due, run_one
from lecture_assistant.live import translation as live_translation
from lecture_assistant.live.events import EventBroker, MemoryEventBroker, RedisEventBroker
from lecture_assistant.live.ingest import IngestDeps, IngestSession
from lecture_assistant.live.service import live_transcript
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.transcripts.models import Transcript, TranscriptSegment, TranslationUnit
from tests.conftest import MakeUser
from tests.courses_support import World
from tests.jobs_support import recorded_lecture
from tests.live_support import SCRIPT, frame, recording
from tests.sse_support import sse_response

TARGETS = ["ar", "en", "zh-Hans"]  # every readable language except French, the source


@pytest.fixture
def translator() -> FakeTranslator:
    return FakeTranslator()


@pytest.fixture
def ingest_deps(app: FastAPI, tmp_path: Path, translator: FakeTranslator) -> IngestDeps:
    return IngestDeps(
        sessionmaker=app.state.sessionmaker,
        store=LocalAudioStore(tmp_path / "audio"),
        asr=ReplayASR(SCRIPT),
        spool_dir=tmp_path / "spool",
        drain_seconds=5,
        events=app.state.event_broker,
        translator=translator,
    )


@pytest.fixture
def job_deps(app: FastAPI, tmp_path: Path, translator: FakeTranslator) -> JobDeps:
    return JobDeps(
        sessionmaker=app.state.sessionmaker,
        store=LocalAudioStore(tmp_path / "audio"),
        batch_asr=ReplayBatchASR(SCRIPT),
        stale_seconds=600,
        max_attempts=2,
        translator=translator,
    )


async def units(db: AsyncSession, transcript_id: uuid.UUID) -> list[TranslationUnit]:
    query = (
        select(TranslationUnit)
        .where(TranslationUnit.transcript_id == transcript_id)
        .order_by(TranslationUnit.language, TranslationUnit.seq_from)
        .execution_options(populate_existing=True)
    )
    return list(await db.scalars(query))


async def current(db: AsyncSession, lecture_id: uuid.UUID) -> Transcript:
    row = await db.scalar(
        select(Transcript)
        .where(Transcript.lecture_id == lecture_id, Transcript.is_current)
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


# --- After the lecture ----------------------------------------------------------------


async def test_final_transcript_is_translated_into_every_readable_language(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    ingest_deps.translator = None  # no live pass here
    _w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps)

    assert await run_due(job_deps) == 3

    final = await current(db, lecture_id)
    rows = await units(db, final.id)
    assert len(rows) == len(SCRIPT) * len(TARGETS)
    assert sorted({row.language for row in rows}) == TARGETS
    first = next(row for row in rows if row.language == "ar")
    assert (first.seq_from, first.seq_to) == (0, 0)
    assert first.text == f"[ar] {SCRIPT[0].text}"
    assert first.model == "fake-translator"
    assert first.prompt_version == "t1"
    # Context: the preceding sentences of the same transcript.
    call = next(c for c in job_deps.translator.calls if c[0] == SCRIPT[3].text)  # type: ignore[attr-defined]
    assert call[3] == (SCRIPT[1].text, SCRIPT[2].text)

    # Running it again translates nothing more.
    await service.enqueue(db, lecture_id, JobKind.TRANSLATE_TRANSCRIPT)
    await db.commit()
    calls = len(job_deps.translator.calls)  # type: ignore[attr-defined]
    assert await run_due(job_deps) == 1
    assert len(job_deps.translator.calls) == calls  # type: ignore[attr-defined]


async def test_a_correction_retranslates_only_its_sentence(
    *,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
    translator: FakeTranslator,
) -> None:
    ingest_deps.translator = None
    w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps)
    await run_due(job_deps)
    final = await current(db, lecture_id)

    response = await client.patch(
        f"/api/v1/lectures/{lecture_id}/transcript/segments/2",
        json={"transcript_id": str(final.id), "text": "Phrase trois corrigée."},
        headers=w.teacher.headers,
    )
    assert response.status_code == 200, response.text

    corrected = await current(db, lecture_id)
    assert corrected.kind == "corrected"
    # Copied from the final version, minus the corrected sentence in every language.
    copied = await units(db, corrected.id)
    assert len(copied) == (len(SCRIPT) - 1) * len(TARGETS)
    assert all(row.seq_from != 2 for row in copied)
    assert len(await units(db, final.id)) == len(SCRIPT) * len(TARGETS)  # untouched

    translator.calls.clear()
    assert await run_due(job_deps) == 1
    assert sorted(c[2] for c in translator.calls) == TARGETS
    redone = [row for row in await units(db, corrected.id) if row.seq_from == 2]
    assert {row.text for row in redone} == {f"[{t}] Phrase trois corrigée." for t in TARGETS}


async def test_translation_waits_while_the_lecture_is_recorded(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, job_deps: JobDeps
) -> None:
    w = await World.build(client, make_user)
    lecture, _ticket = await recording(client, w)
    await service.enqueue(db, uuid.UUID(lecture["id"]), JobKind.TRANSLATE_TRANSCRIPT)
    await db.commit()

    await run_one(job_deps)

    job = await db.scalar(select(ProcessingJob).execution_options(populate_existing=True))
    assert job is not None
    assert (job.status, job.attempts) == ("pending", 0)


async def test_transcript_reads_in_a_language(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    ingest_deps.translator = None
    w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps)
    await run_due(job_deps)
    await client.post(
        f"/api/v1/lectures/{lecture_id}/transcript/publish", headers=w.teacher.headers
    )
    url = f"/api/v1/lectures/{lecture_id}/transcript"

    body = (
        await client.get(url, params={"lang": "ar", "limit": 5}, headers=w.student.headers)
    ).json()
    assert [(t["seq_from"], t["lang"]) for t in body["translations"]] == [
        (i, "ar") for i in range(5)
    ]
    assert body["translations"][0]["text"] == f"[ar] {SCRIPT[0].text}"
    plain = (await client.get(url, headers=w.student.headers)).json()
    assert plain["translations"] == []
    unknown = await client.get(url, params={"lang": "xx"}, headers=w.student.headers)
    assert unknown.status_code == 422
    assert unknown.json()["type"].endswith("unknown-language")


class FlakyTranslator(FakeTranslator):
    """Fails one sentence in one language until `heal()` (a model's wrong-script answer)."""

    def __init__(self, bad_text: str, bad_language: str) -> None:
        super().__init__()
        self.bad = (bad_text, bad_language)

    def heal(self) -> None:
        self.bad = ("", "")

    async def translate(
        self, text: str, *, source: str, target: str, context: Sequence[str] = ()
    ) -> str:
        if (text, target) == self.bad:
            self.calls.append((text, source, target, tuple(context)))
            raise TranslationError("wrong-script")
        return await super().translate(text, source=source, target=target, context=context)


async def test_one_bad_sentence_does_not_block_the_rest(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    ingest_deps.translator = None
    flaky = FlakyTranslator(SCRIPT[1].text, "ar")
    job_deps.translator = flaky
    w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps)

    await run_due(job_deps)

    final = await current(db, lecture_id)
    rows = await units(db, final.id)
    # Every other sentence and every other language is translated.
    assert len(rows) == len(SCRIPT) * len(TARGETS) - 1
    assert (1, "ar") not in {(row.seq_from, row.language) for row in rows}
    job = await db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.kind == JobKind.TRANSLATE_TRANSCRIPT.value)
        .execution_options(populate_existing=True)
    )
    assert job is not None
    assert (job.status, job.last_error) == ("pending", "TranslationIncompleteError")
    url = f"/api/v1/lectures/{lecture_id}/transcript"
    body = (await client.get(url, params={"lang": "ar"}, headers=w.teacher.headers)).json()
    assert body["translating"] is True

    # The retry asks only for the missing sentence.
    flaky.heal()
    calls = len(flaky.calls)
    await db.execute(
        update(ProcessingJob).where(ProcessingJob.id == job.id).values(run_after=func.now())
    )
    await db.commit()
    await run_due(job_deps)

    assert len(await units(db, final.id)) == len(SCRIPT) * len(TARGETS)
    assert [call[:3] for call in flaky.calls[calls:]] == [(SCRIPT[1].text, "fr", "ar")]
    body = (await client.get(url, params={"lang": "ar"}, headers=w.teacher.headers)).json()
    assert body["translating"] is False


async def test_jobs_wait_while_any_lecture_is_live(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    ingest_deps.translator = None
    await recorded_lecture(client, make_user, ingest_deps)
    other = await World.build(client, make_user)
    await recording(client, other)  # another lecture is being recorded right now
    job_deps.yield_to_live = True

    assert await run_due(job_deps) == 0
    pending = await db.scalar(select(func.count()).where(ProcessingJob.status == "pending"))
    assert pending == 1  # the final transcript waits, untouched

    job_deps.yield_to_live = False
    assert await run_due(job_deps) == 3


# --- Live ------------------------------------------------------------------------------


async def live_runtime(
    client: httpx.AsyncClient, make_user: MakeUser, deps: IngestDeps
) -> tuple[World, IngestSession]:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    runtime = await IngestSession.load(uuid.UUID(ticket["session"]["id"]), deps)
    assert runtime is not None
    return w, runtime


async def wait_for_units(db: AsyncSession, transcript_id: uuid.UUID, count: int) -> None:
    async with asyncio.timeout(10):
        while True:
            total = await db.scalar(
                select(func.count()).where(TranslationUnit.transcript_id == transcript_id)
            )
            if total == count:
                return
            await asyncio.sleep(0.05)


async def test_live_sentences_are_translated_for_wanted_languages_only(
    *,
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    translator: FakeTranslator,
) -> None:
    broker: MemoryEventBroker = app.state.event_broker
    _w, runtime = await live_runtime(client, make_user, ingest_deps)
    await broker.want_language(runtime.lecture_id, "ar", 60)
    await broker.want_language(runtime.lecture_id, "fr", 60)  # the spoken language itself

    for seq in range(320):
        await runtime.add_frame(seq, frame(seq))
    await wait_for_units(db, runtime.transcript_id, len(SCRIPT))
    await runtime.finish(319, via_recorder=True)
    assert runtime.final_translation is not None
    await runtime.final_translation

    rows = await units(db, runtime.transcript_id)
    assert {row.language for row in rows} == {"ar"}
    assert [row.text for row in rows] == [f"[ar] {line.text}" for line in SCRIPT]
    assert len(translator.calls) == len(SCRIPT)  # once per sentence and language
    events = list(await broker.read(runtime.lecture_id, "0-0", block_ms=0, count=1000))
    published = [e.data for e in events if e.event == "translation"]
    assert [(d["seq_from"], d["lang"]) for d in published] == [(i, "ar") for i in range(20)]
    assert published[0]["text"] == f"[ar] {SCRIPT[0].text}"
    assert published[0]["session_id"] == str(runtime.session_id)


async def test_live_translation_failure_is_announced_once(
    *,
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live_translation, "RETRY_DELAYS", (0, 0, 0))
    failing = FakeTranslator(fail=True)
    ingest_deps.translator = failing
    broker: MemoryEventBroker = app.state.event_broker
    _w, runtime = await live_runtime(client, make_user, ingest_deps)
    await broker.want_language(runtime.lecture_id, "en", 60)
    for seq in range(30):
        await runtime.add_frame(seq, frame(seq))
    await runtime.finish(29, via_recorder=True)
    assert runtime.final_translation is not None
    await runtime.final_translation
    assert runtime._translation is not None
    await runtime._translation.run_once()  # failed sentences are not retried forever

    assert await units(db, runtime.transcript_id) == []
    events = await broker.read(runtime.lecture_id, "0-0", block_ms=0, count=1000)
    failed = [e.data for e in events if e.event == "translation.failed"]
    assert [(d["seq_from"], d["lang"]) for d in failed] == [(0, "en"), (1, "en"), (2, "en")]
    assert len(failing.calls) == 3 * 4  # first try plus three retries per sentence


async def test_no_reader_means_no_live_translation(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    translator: FakeTranslator,
) -> None:
    _w, runtime = await live_runtime(client, make_user, ingest_deps)
    for seq in range(30):
        await runtime.add_frame(seq, frame(seq))
    await runtime.finish(29, via_recorder=True)
    assert runtime.final_translation is not None
    await runtime.final_translation

    assert translator.calls == []
    assert await units(db, runtime.transcript_id) == []


async def test_live_stream_sends_only_the_chosen_language(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)
    lecture_id = uuid.UUID(lecture["id"])
    transcript = await live_transcript(db, lecture_id)
    db.add(
        TranscriptSegment(
            transcript_id=transcript.id,
            seq=0,
            recording_session_id=uuid.UUID(ticket["session"]["id"]),
            start_ms=0,
            end_ms=900,
            text="Bonjour.",
        )
    )
    db.add(
        TranslationUnit(
            transcript_id=transcript.id,
            language="ar",
            seq_from=0,
            seq_to=0,
            text="مرحبا.",
            model="fake",
            prompt_version="t1",
        )
    )
    await db.commit()
    broker: MemoryEventBroker = app.state.event_broker
    path = f"/api/v1/lectures/{lecture_id}/live"

    async with sse_response(app, f"{path}?lang=ar", w.student.headers) as stream:
        snapshot = await stream.next()
        assert snapshot.data["translations"] == [
            {"seq_from": 0, "seq_to": 0, "lang": "ar", "text": "مرحبا."}
        ]
        assert await broker.wanted_languages(lecture_id) == {"ar"}
        await broker.append(
            lecture_id, "translation", {"seq_from": 1, "seq_to": 1, "lang": "en", "text": "x"}
        )
        await broker.append(
            lecture_id, "translation.failed", {"seq_from": 1, "seq_to": 1, "lang": "ar"}
        )
        event = await stream.next()
        assert (event.event, event.data["lang"]) == ("translation.failed", "ar")

    async with sse_response(app, path, w.student.headers) as stream:
        snapshot = await stream.next()
        assert snapshot.data["translations"] == []
        await broker.append(
            lecture_id, "translation", {"seq_from": 2, "seq_to": 2, "lang": "ar", "text": "y"}
        )
        await broker.append(
            lecture_id, "status", {"session_id": ticket["session"]["id"], "status": "paused"}
        )
        assert (await stream.next()).event == "status"

    unknown = await client.get(f"{path}?lang=xx", headers=w.student.headers)
    assert unknown.status_code == 422


@pytest.fixture(params=["memory", "redis"])
async def broker(request: pytest.FixtureRequest) -> AsyncIterator[EventBroker]:
    if request.param == "memory":
        yield MemoryEventBroker()
        return
    url = os.environ.get("TEST_REDIS_URL")
    if not url:
        pytest.skip("set TEST_REDIS_URL for the real Redis adapter")
    redis = Redis.from_url(url, socket_connect_timeout=1)
    prefix = f"test-lang:{uuid.uuid4()}"
    try:
        yield RedisEventBroker(redis, prefix=prefix)
    finally:
        keys = [key async for key in redis.scan_iter(match=f"{prefix}:*")]
        if keys:
            await redis.delete(*keys)
        await redis.aclose()


async def test_wanted_languages_expire(broker: EventBroker) -> None:
    lecture = uuid.uuid4()
    await broker.want_language(lecture, "ar", 60)
    await broker.want_language(lecture, "en", 1)
    assert await broker.wanted_languages(lecture) == {"ar", "en"}
    assert await broker.wanted_languages(uuid.uuid4()) == set()
    await asyncio.sleep(1.1)
    assert await broker.wanted_languages(lecture) == {"ar"}
