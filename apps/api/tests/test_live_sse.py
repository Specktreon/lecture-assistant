import asyncio
import time
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.models import UserSession
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.auth.models import Role, User, UserRole
from lecture_assistant.auth.service import RoleCache, load_principal
from lecture_assistant.courses.models import Course, CourseEnrollment
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.live import sse
from lecture_assistant.live.events import EventBrokerUnavailable, MemoryEventBroker, StreamEvent
from lecture_assistant.live.service import live_transcript
from lecture_assistant.transcripts.models import TranscriptSegment
from tests.conftest import MakeUser
from tests.courses_support import World
from tests.fakes import KeyPair, make_claims
from tests.live_support import recording
from tests.sse_support import sse_response


async def add_final(db: AsyncSession, lecture_id: str, session_id: str, seq: int) -> dict[str, Any]:
    transcript = await live_transcript(db, uuid.UUID(lecture_id))
    row = TranscriptSegment(
        transcript_id=transcript.id,
        recording_session_id=uuid.UUID(session_id),
        seq=seq,
        start_ms=seq * 1000,
        end_ms=seq * 1000 + 900,
        text=f"Phrase {seq}",
    )
    db.add(row)
    await db.commit()
    return {
        "seq": seq,
        "text": row.text,
        "start_ms": row.start_ms,
        "end_ms": row.end_ms,
        "recording_session_id": session_id,
    }


def rapid_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sse, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(sse, "AUTH_CHECK_SECONDS", 0.02)
    monkeypatch.setattr(sse, "READ_BLOCK_MS", 10)


async def test_live_snapshot_has_last_200_finals_and_source_state(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)
    lecture_id = uuid.UUID(lecture["id"])
    transcript = await live_transcript(db, lecture_id)
    for seq in range(205):
        db.add(
            TranscriptSegment(
                transcript_id=transcript.id,
                seq=seq,
                recording_session_id=uuid.UUID(ticket["session"]["id"]),
                start_ms=seq * 1000,
                end_ms=seq * 1000 + 900,
                text=f"Phrase {seq}",
            )
        )
    await db.commit()
    broker: MemoryEventBroker = app.state.event_broker
    cursor = await broker.append(
        lecture_id,
        "status",
        {"session_id": ticket["session"]["id"], "status": "reconnecting_source"},
    )
    async with sse_response(
        app, f"/api/v1/lectures/{lecture_id}/live", w.student.headers
    ) as stream:
        event = await stream.next()
        assert stream.status == 200
        assert stream.headers["content-type"].startswith("text/event-stream")
        assert stream.headers["cache-control"] == "no-cache, no-transform"
        assert stream.headers["x-accel-buffering"] == "no"
        assert event.event == "snapshot"
        assert event.id == cursor
        assert event.data["source_status"] == "reconnecting_source"
        assert [row["seq"] for row in event.data["segments"]] == list(range(5, 205))
        assert app.state.engine.pool.checkedout() == 0
    assert app.state.engine.pool.checkedout() == 0


async def test_valid_cursor_replays_exactly_missing_events(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)
    lecture_id = uuid.UUID(lecture["id"])
    broker: MemoryEventBroker = app.state.event_broker
    first = await broker.append(
        lecture_id, "segment.final", await add_final(db, lecture["id"], ticket["session"]["id"], 0)
    )
    second = await broker.append(
        lecture_id, "segment.partial", {"pid": "p1", "text": "Une phrase", "start_ms": 1000}
    )
    third = await broker.append(
        lecture_id, "segment.final", await add_final(db, lecture["id"], ticket["session"]["id"], 1)
    )
    headers = {**w.student.headers, "Last-Event-ID": first}
    async with sse_response(app, f"/api/v1/lectures/{lecture_id}/live", headers) as stream:
        events = [await stream.next(), await stream.next()]
        assert [(event.event, event.id) for event in events] == [
            ("segment.partial", second),
            ("segment.final", third),
        ]
        assert stream.messages.empty()


async def test_live_session_without_an_attached_recorder_shows_reconnecting_source(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, _ticket = await recording(client, w)
    async with sse_response(
        app, f"/api/v1/lectures/{lecture['id']}/live", w.student.headers
    ) as stream:
        event = await stream.next()
        assert event.data["session"]["status"] == "live"
        assert event.data["source_status"] == "reconnecting_source"


@pytest.mark.parametrize("cursor", ["1-0", "garbage", "999-0", "0-0", "1-0\ndata: fake"])
async def test_trimmed_invalid_or_future_cursor_receives_fresh_snapshot(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, cursor: str
) -> None:
    w = await World.build(client, make_user)
    lecture, _ticket = await recording(client, w)
    lecture_id = uuid.UUID(lecture["id"])
    broker = MemoryEventBroker(maxlen=2)
    app.state.event_broker = broker
    for index in range(3):
        tail = await broker.append(lecture_id, "status", {"status": "live", "index": index})
    async with sse_response(
        app, f"/api/v1/lectures/{lecture_id}/live", {**w.student.headers, "Last-Event-ID": cursor}
    ) as stream:
        event = await stream.next()
        assert event.event == "snapshot"
        assert event.id == tail


async def test_final_committed_during_snapshot_is_visible_and_replayed_without_a_gap(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)
    lecture_id = uuid.UUID(lecture["id"])

    class ConcurrentFinal(MemoryEventBroker):
        inserted = False

        async def source_status(self, target: uuid.UUID) -> dict[str, Any] | None:
            if not self.inserted:
                self.inserted = True
                data = await add_final(db, lecture["id"], ticket["session"]["id"], 0)
                await self.append(target, "segment.final", data)
            return await super().source_status(target)

    app.state.event_broker = ConcurrentFinal()
    async with sse_response(
        app, f"/api/v1/lectures/{lecture_id}/live", w.student.headers
    ) as stream:
        initial = await stream.next()
        following = await stream.next()
        assert initial.event == "snapshot"
        assert initial.id == "0-0"
        assert initial.data["segments"][0]["seq"] == 0
        assert following.event == "segment.final"
        assert following.data["seq"] == 0
        assert following.id == "1-0"


async def test_heartbeat_snapshot_heals_a_final_whose_redis_publish_was_lost(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rapid_stream(monkeypatch)
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)
    async with sse_response(
        app, f"/api/v1/lectures/{lecture['id']}/live", w.student.headers
    ) as stream:
        assert (await stream.next()).data["segments"] == []
        await add_final(db, lecture["id"], ticket["session"]["id"], 0)
        reconciled = await stream.next()
        heartbeat = await stream.next()
        assert reconciled.event == "snapshot"
        assert reconciled.data["segments"][0]["seq"] == 0
        assert heartbeat.event == "heartbeat"
        assert heartbeat.id is None
        assert "t" in heartbeat.data
        assert app.state.engine.pool.checkedout() == 0


async def test_redis_failure_clears_the_cursor_and_finishes_after_a_durable_snapshot(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)
    await add_final(db, lecture["id"], ticket["session"]["id"], 0)

    class Unavailable(MemoryEventBroker):
        async def bounds(self, lecture_id: uuid.UUID) -> Any:
            raise EventBrokerUnavailable()

    app.state.event_broker = Unavailable()
    async with sse_response(
        app,
        f"/api/v1/lectures/{lecture['id']}/live",
        {**w.student.headers, "Last-Event-ID": "10-0"},
    ) as stream:
        event = await stream.next()
        assert event.event == "snapshot"
        assert event.id == ""
        assert event.data["segments"][0]["seq"] == 0
        await asyncio.wait_for(stream.task, timeout=1)


async def test_retention_advancing_during_a_blocked_read_resets_before_advancing_cursor(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)
    lecture_id = uuid.UUID(lecture["id"])

    class TrimDuringRead(MemoryEventBroker):
        trimmed = False

        async def read(
            self, target: uuid.UUID, after_id: str, *, block_ms: int = 1000, count: int = 100
        ) -> list[StreamEvent]:
            if not self.trimmed:
                self.trimmed = True
                await self.append(target, "status", {"status": "paused"})
            return await super().read(target, after_id, block_ms=block_ms, count=count)

    broker = TrimDuringRead(maxlen=2)
    app.state.event_broker = broker
    first = await broker.append(lecture_id, "status", {"status": "live"})
    final = await add_final(db, lecture["id"], ticket["session"]["id"], 0)
    await broker.append(lecture_id, "segment.final", final)
    async with sse_response(
        app, f"/api/v1/lectures/{lecture_id}/live", {**w.student.headers, "Last-Event-ID": first}
    ) as stream:
        event = await stream.next()
        assert event.event == "snapshot"
        assert event.id == "3-0"
        assert event.data["segments"][0]["seq"] == 0


async def test_redis_read_outage_resets_and_recovery_snapshots_lost_publication(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)

    class ReadFailure(MemoryEventBroker):
        failing = True

        async def read(
            self, lecture_id: uuid.UUID, after_id: str, *, block_ms: int = 1000, count: int = 100
        ) -> list[StreamEvent]:
            if self.failing:
                raise EventBrokerUnavailable()
            return await super().read(lecture_id, after_id, block_ms=block_ms, count=count)

    broker = ReadFailure()
    app.state.event_broker = broker
    path = f"/api/v1/lectures/{lecture['id']}/live"
    async with sse_response(app, path, w.student.headers) as stream:
        assert (await stream.next()).id == "0-0"
        assert (await stream.next()).id == ""
        await asyncio.wait_for(stream.task, timeout=1)
    await add_final(db, lecture["id"], ticket["session"]["id"], 0)
    broker.failing = False
    async with sse_response(app, path, w.student.headers) as stream:
        snapshot = await stream.next()
        assert snapshot.event == "snapshot"
        assert snapshot.data["segments"][0]["seq"] == 0


@pytest.mark.parametrize(
    "revocation", ["enrollment", "role", "disabled", "course", "lecture", "logout"]
)
async def test_open_stream_closes_after_access_or_session_revocation(
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    *,
    revocation: str,
) -> None:
    rapid_stream(monkeypatch)
    w = await World.build(client, make_user)
    lecture, _ticket = await recording(client, w)
    app.state.role_cache = RoleCache(3600)
    principal = await load_principal(db, w.student.id)
    assert principal is not None
    app.state.role_cache.put(principal)
    await db.commit()
    async with sse_response(
        app, f"/api/v1/lectures/{lecture['id']}/live", w.student.headers
    ) as stream:
        await stream.next()
        if revocation == "enrollment":
            await db.execute(
                update(CourseEnrollment)
                .where(
                    CourseEnrollment.course_id == uuid.UUID(w.course_id),
                    CourseEnrollment.user_id == w.student.id,
                )
                .values(status="removed")
            )
        elif revocation == "role":
            await db.execute(
                delete(UserRole).where(
                    UserRole.user_id == w.student.id, UserRole.role == Role.STUDENT.value
                )
            )
        elif revocation == "disabled":
            await db.execute(update(User).where(User.id == w.student.id).values(status="disabled"))
        elif revocation == "course":
            await db.execute(
                update(Course).where(Course.id == uuid.UUID(w.course_id)).values(status="archived")
            )
        elif revocation == "lecture":
            await db.execute(
                update(Lecture)
                .where(Lecture.id == uuid.UUID(lecture["id"]))
                .values(status="archived")
            )
        else:
            await db.execute(
                update(UserSession)
                .where(UserSession.user_id == w.student.id, UserSession.ended_at.is_(None))
                .values(ended_at=now_utc(), end_reason="logout")
            )
        await db.commit()
        await asyncio.wait_for(stream.task, timeout=1)
        assert app.state.engine.pool.checkedout() == 0


async def test_stream_closes_at_verified_token_expiry(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, keys: KeyPair
) -> None:
    w = await World.build(client, make_user)
    lecture, _ticket = await recording(client, w)
    expires = int(time.time()) + 2
    token = keys.sign(make_claims(w.student.id, w.student.email, exp=expires))
    async with sse_response(
        app, f"/api/v1/lectures/{lecture['id']}/live", {"Authorization": f"Bearer {token}"}
    ) as stream:
        assert (await stream.next()).event == "snapshot"
        await asyncio.wait_for(stream.task, timeout=2.2)
        assert time.time() >= expires
        assert app.state.engine.pool.checkedout() == 0


async def test_forbidden_stream_does_not_read_the_event_log(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture, _ticket = await recording(client, w)
    async with sse_response(
        app, f"/api/v1/lectures/{lecture['id']}/live", w.outsider.headers
    ) as stream:
        assert stream.status == 404
        await asyncio.wait_for(stream.task, timeout=1)
        assert not stream.messages.qsize()
    async with sse_response(app, f"/api/v1/lectures/{lecture['id']}/live", {}) as stream:
        assert stream.status == 401


async def test_cors_preflight_allows_replay_cursor_header(client: httpx.AsyncClient) -> None:
    response = await client.options(
        f"/api/v1/lectures/{uuid.uuid4()}/live",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization,Last-Event-ID",
        },
    )
    assert response.status_code == 200
    assert "last-event-id" in response.headers["access-control-allow-headers"].lower()
