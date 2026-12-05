import json
import uuid
from datetime import timedelta

import httpx
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.models import UserSession
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.auth.models import Role, UserStatus
from lecture_assistant.core.ratelimit import MemoryRateLimiter
from tests.conftest import AppUser, MakeUser
from tests.helpers import events


def event(name: str = "notes.read", **overrides: object) -> dict[str, object]:
    return {
        "event_id": str(uuid.uuid4()),
        "event_name": name,
        "occurred_at": now_utc().isoformat(),
        "properties": {"seconds": 42, "scroll_pct": 75},
        "client": {"surface": "web", "app_version": "0.3.0", "ua_family": "Safari"},
        **overrides,
    }


# --- Sessions ----------------------------------------------------------------------


async def test_requests_share_one_session(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)

    for _ in range(3):
        await client.get(
            "/api/v1/me", headers={**user.headers, "User-Agent": "Mozilla Firefox/140"}
        )

    sessions = list(await db.scalars(select(UserSession)))
    assert len(sessions) == 1
    assert sessions[0].ua_family == "Firefox"
    assert len(await events(db, "session.started")) == 1


async def test_inactivity_over_30_minutes_starts_new_session(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)
    await client.get("/api/v1/me", headers=user.headers)
    long_ago = now_utc() - timedelta(minutes=31)
    await db.execute(update(UserSession).values(started_at=long_ago, last_seen_at=long_ago))
    await db.commit()

    await client.get("/api/v1/me", headers=user.headers)

    sessions = list(
        await db.scalars(
            select(UserSession)
            .order_by(UserSession.started_at)
            .execution_options(populate_existing=True)
        )
    )
    assert [s.end_reason for s in sessions] == ["timeout", None]
    assert sessions[0].ended_at == long_ago
    [ended] = await events(db, "session.ended")
    assert ended.properties == {"reason": "timeout", "duration_s": 0}
    assert len(await events(db, "session.started")) == 2


# --- POST /events ------------------------------------------------------------------


async def test_valid_events_are_stored_with_server_identity(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)
    lecture = uuid.uuid4()

    response = await client.post(
        "/api/v1/events",
        json={"events": [event(lecture_id=str(lecture))]},
        headers=user.headers,
    )

    assert response.status_code == 202
    assert response.json() == {"accepted": 1, "dropped": 0}
    [stored] = await events(db, "notes.read")
    assert stored.user_id == user.id
    assert stored.session_id is not None
    assert stored.lecture_id == lecture
    assert stored.category == "engagement"
    assert stored.properties == {"seconds": 42, "scroll_pct": 75}
    assert stored.client == {"surface": "web", "app_version": "0.3.0", "ua_family": "Safari"}


async def test_bad_events_are_dropped_not_stored(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)
    batch = [
        event(),
        event("made.up"),
        event("auth.login_succeeded", properties={}),  # server-only
        event(properties={"seconds": -1, "scroll_pct": 10}),
        event(occurred_at=(now_utc() - timedelta(days=8)).isoformat()),
        event(occurred_at=(now_utc() + timedelta(hours=1)).isoformat()),
        event(properties={"seconds": 5, "scroll_pct": 5, "transcript": "secret words"}),
    ]

    response = await client.post("/api/v1/events", json={"events": batch}, headers=user.headers)

    assert response.json() == {"accepted": 2, "dropped": 5}
    stored = await events(db, "notes.read")
    assert len(stored) == 2
    assert all("transcript" not in e.properties for e in stored)


async def test_events_are_idempotent_by_event_id(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)
    same = event()

    for _ in range(2):
        await client.post("/api/v1/events", json={"events": [same, same]}, headers=user.headers)

    assert len(await events(db, "notes.read")) == 1


async def test_batches_are_limited_to_50(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)

    ok = await client.post(
        "/api/v1/events", json={"events": [event() for _ in range(50)]}, headers=user.headers
    )
    too_many = await client.post(
        "/api/v1/events", json={"events": [event() for _ in range(51)]}, headers=user.headers
    )
    empty = await client.post("/api/v1/events", json={"events": []}, headers=user.headers)

    assert ok.json()["accepted"] == 50
    assert too_many.status_code == 422
    assert empty.status_code == 422


async def test_event_ids_must_be_ulid_or_uuid(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)

    ulid = await client.post(
        "/api/v1/events",
        json={"events": [event(event_id="01JA2B3C4D5E6F7G8H9JKMNPQR")]},
        headers=user.headers,
    )
    text = await client.post(
        "/api/v1/events", json={"events": [event(event_id="hello world")]}, headers=user.headers
    )

    assert ulid.json()["accepted"] == 1
    assert text.status_code == 422


async def test_events_are_rate_limited_per_user(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    app: FastAPI,
) -> None:
    app.state.rate_limiter = MemoryRateLimiter()
    user: AppUser = await make_user(Role.STUDENT)

    statuses = [
        (
            await client.post("/api/v1/events", json={"events": [event()]}, headers=user.headers)
        ).status_code
        for _ in range(61)
    ]

    assert statuses[:60] == [202] * 60
    assert statuses[60] == 429


async def test_beacon_accepts_token_in_text_body(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    user: AppUser = await make_user(Role.STUDENT)
    body = json.dumps({"access_token": user.token, "events": [event()]})

    response = await client.post(
        "/api/v1/events/beacon", content=body, headers={"Content-Type": "text/plain;charset=UTF-8"}
    )

    assert response.status_code == 202
    assert response.json() == {"accepted": 1, "dropped": 0}
    [stored] = await events(db, "notes.read")
    assert stored.user_id == user.id


async def test_beacon_rejects_bad_tokens_and_bodies(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    disabled: AppUser = await make_user(Role.STUDENT, status=UserStatus.DISABLED)

    async def post(content: str | bytes) -> httpx.Response:
        return await client.post(
            "/api/v1/events/beacon", content=content, headers={"Content-Type": "text/plain"}
        )

    no_token = await post(json.dumps({"access_token": "", "events": [event()]}))
    blocked = await post(json.dumps({"access_token": disabled.token, "events": [event()]}))
    garbage = await post("not json")
    huge = await post(b"x" * (65 * 1024))

    assert no_token.status_code == 401
    assert blocked.status_code == 403
    assert garbage.status_code == 422
    assert huge.status_code == 413
