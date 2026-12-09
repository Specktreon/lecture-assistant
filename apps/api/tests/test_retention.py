"""Retention (ADR 0029): audio and raw analytics are deleted after their periods."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.ai.replay import ReplayASR, ReplayBatchASR
from lecture_assistant.ai.translate import FakeTranslator
from lecture_assistant.analytics.models import AnalyticsEvent, UserSession
from lecture_assistant.core.config import Settings
from lecture_assistant.jobs.models import JobKind
from lecture_assistant.jobs.runner import JobDeps, run_due
from lecture_assistant.jobs.service import enqueue
from lecture_assistant.live.ingest import IngestDeps
from lecture_assistant.live.models import Recording
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.retention.service import apply_retention, months_before
from tests.conftest import MakeUser, make_settings
from tests.courses_support import World
from tests.helpers import audit
from tests.jobs_support import recorded_lecture
from tests.live_support import SCRIPT


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(audio_store_dir=tmp_path / "audio")


@pytest.fixture
def store(settings: Settings) -> LocalAudioStore:
    return LocalAudioStore(settings.audio_store_dir)


@pytest.fixture
def ingest_deps(app: FastAPI, tmp_path: Path, store: LocalAudioStore) -> IngestDeps:
    return IngestDeps(
        sessionmaker=app.state.sessionmaker,
        store=store,
        asr=ReplayASR(SCRIPT),
        spool_dir=tmp_path / "spool",
        drain_seconds=5,
    )


@pytest.fixture
def job_deps(app: FastAPI, store: LocalAudioStore) -> JobDeps:
    return JobDeps(
        sessionmaker=app.state.sessionmaker,
        store=store,
        batch_asr=ReplayBatchASR(SCRIPT),
        stale_seconds=600,
        max_attempts=2,
        translator=FakeTranslator(),
    )


async def processed(
    client: httpx.AsyncClient, make_user: MakeUser, ingest_deps: IngestDeps, job_deps: JobDeps
) -> tuple[World, uuid.UUID, Path]:
    """A transcribed lecture and the folder holding its audio files."""
    w, lecture_id, session_id = await recorded_lecture(client, make_user, ingest_deps)
    assert await run_due(job_deps) == 3
    folder = ingest_deps.store.local_path(f"{lecture_id}/{session_id}")
    assert (folder / "master.wav").is_file()
    return w, lecture_id, folder


async def staff_view(client: httpx.AsyncClient, w: World, lecture_id: uuid.UUID) -> dict[str, Any]:
    response = await client.get(
        f"/api/v1/lectures/{lecture_id}/transcript", headers=w.teacher.headers
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_admins_read_and_change_the_retention_periods(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    url = "/api/v1/admin/settings/retention"

    assert (await client.get(url, headers=w.admin.headers)).json() == {
        "audio_days": 90,
        "events_months": 13,
    }
    changed = await client.put(
        url, json={"audio_days": 30, "events_months": 13}, headers=w.admin.headers
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["audio_days"] == 30
    (entry,) = await audit(db, "retention.updated")
    assert (entry.before, entry.after) == (
        {"audio_days": 90, "events_months": 13},
        {"audio_days": 30, "events_months": 13},
    )
    same = await client.put(
        url, json={"audio_days": 30, "events_months": 13}, headers=w.admin.headers
    )
    assert same.status_code == 200
    assert len(await audit(db, "retention.updated")) == 1  # no change, no entry

    bad = await client.put(
        url, json={"audio_days": -1, "events_months": 0}, headers=w.admin.headers
    )
    assert bad.status_code == 422
    student = await client.put(
        url, json={"audio_days": 1, "events_months": 1}, headers=w.student.headers
    )
    assert student.status_code == 403


async def test_audio_is_deleted_after_its_period(  # noqa: PLR0917 - fixtures
    client: httpx.AsyncClient,
    db: AsyncSession,
    app: FastAPI,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id, folder = await processed(client, make_user, ingest_deps, job_deps)
    body = await staff_view(client, w, lecture_id)
    (audio,) = body["recordings"]
    due = datetime.fromisoformat(audio["delete_after"])
    assert timedelta(days=89) < due - datetime.now(UTC) <= timedelta(days=90)
    sessionmaker = app.state.sessionmaker

    early = await apply_retention(sessionmaker, ingest_deps.store, due - timedelta(minutes=1))
    assert early.recordings == 0
    assert folder.is_dir()

    # A pending transcription job still needs the audio.
    async with sessionmaker() as session:
        await enqueue(session, lecture_id, JobKind.FINAL_TRANSCRIPT)
        await session.commit()
    held = await apply_retention(sessionmaker, ingest_deps.store, due + timedelta(days=1))
    assert held.recordings == 0
    assert await run_due(job_deps) >= 1

    later = await apply_retention(sessionmaker, ingest_deps.store, due + timedelta(days=1))
    assert later.recordings == 1
    assert not folder.exists()  # master and chunks
    recording = await db.scalar(select(Recording).execution_options(populate_existing=True))
    assert recording is not None
    assert recording.deleted_at is not None
    (entry,) = await audit(db, "recording.audio_deleted")
    assert entry.actor_id is None
    assert entry.after == {
        "recording_id": str(recording.id),
        "reason": "retention",
    }
    assert (
        await apply_retention(sessionmaker, ingest_deps.store, due + timedelta(days=2))
    ).recordings == 0

    body = await staff_view(client, w, lecture_id)
    assert body["recordings"] == []
    assert body["audio_deleted"] is True
    assert [s["text"] for s in body["segments"]] == [line.text for line in SCRIPT]
    played = await client.get(audio["url"])
    assert played.status_code == 404
    again = await client.post(
        f"/api/v1/lectures/{lecture_id}/transcript/reprocess", headers=w.teacher.headers
    )
    assert again.status_code == 409
    assert again.json()["type"].endswith("audio-deleted")


async def test_publication_starts_the_audio_period(
    client: httpx.AsyncClient,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id, _folder = await processed(client, make_user, ingest_deps, job_deps)
    before = (await staff_view(client, w, lecture_id))["recordings"][0]["delete_after"]
    published = await client.post(
        f"/api/v1/lectures/{lecture_id}/transcript/publish", headers=w.teacher.headers
    )
    assert published.status_code == 200
    after = (await staff_view(client, w, lecture_id))["recordings"][0]["delete_after"]
    assert datetime.fromisoformat(after) > datetime.fromisoformat(before)


async def test_teachers_delete_audio_early(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id, folder = await processed(client, make_user, ingest_deps, job_deps)
    url = f"/api/v1/lectures/{lecture_id}/audio"

    assert (await client.delete(url, headers=w.student.headers)).status_code == 403
    assert (await client.delete(url, headers=w.outsider.headers)).status_code == 404
    assert folder.is_dir()

    response = await client.delete(url, headers=w.teacher.headers)

    assert response.status_code == 204, response.text
    assert not folder.exists()
    (entry,) = await audit(db, "recording.audio_deleted")
    assert entry.actor_id == w.teacher.id
    assert entry.after is not None
    assert entry.after["reason"] == "teacher"
    assert (await staff_view(client, w, lecture_id))["audio_deleted"] is True
    assert (await client.delete(url, headers=w.teacher.headers)).status_code == 204


async def test_audio_being_transcribed_cannot_be_deleted(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
) -> None:
    w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps)
    # Ending the recording queued the final transcript job; it has not run yet.
    response = await client.delete(
        f"/api/v1/lectures/{lecture_id}/audio", headers=w.teacher.headers
    )
    assert response.status_code == 409
    assert response.json()["type"].endswith("audio-in-use")


async def test_old_events_and_sessions_are_deleted(
    db: AsyncSession, app: FastAPI, make_user: MakeUser, store: LocalAudioStore
) -> None:
    user = await make_user()
    now = datetime(2026, 12, 9, 4, 27, tzinfo=UTC)
    old, recent = now - timedelta(days=400), now - timedelta(days=300)
    for moment in (old, recent):
        await db.execute(
            text("select public.ensure_analytics_partition(cast(:d as date))"),
            {"d": moment.date().replace(day=1)},
        )
        db.add(
            AnalyticsEvent(
                event_id=str(uuid.uuid4()),
                event_name="lecture.opened",
                category="usage",
                occurred_at=moment,
                user_id=user.id,
                properties={},
            )
        )
        db.add(
            UserSession(user_id=user.id, started_at=moment, last_seen_at=moment, ended_at=moment)
        )
    await db.commit()

    result = await apply_retention(app.state.sessionmaker, store, now)

    assert (result.events, result.sessions) == (1, 1)
    left = await db.scalars(
        select(AnalyticsEvent.occurred_at).execution_options(populate_existing=True)
    )
    assert list(left) == [recent]


def test_months_before_clamps_to_the_month_end() -> None:
    assert months_before(datetime(2026, 3, 31, tzinfo=UTC), 1) == datetime(2026, 2, 28, tzinfo=UTC)
    assert months_before(datetime(2026, 12, 9, tzinfo=UTC), 13) == datetime(2025, 11, 9, tzinfo=UTC)
