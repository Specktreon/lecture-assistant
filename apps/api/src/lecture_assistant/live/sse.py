"""Authenticated student live delivery, replayed from the lecture's Redis Stream.

No database connection lives as long as a viewer. Each authorization refresh and
snapshot uses its own short session; Redis reads are bounded so disconnect, expiry
and access changes can terminate a stream promptly.
"""

import contextlib
import json
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lecture_assistant.analytics.models import UserSession
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.auth.deps import CurrentClaims, bearer_token
from lecture_assistant.auth.service import load_principal
from lecture_assistant.auth.tokens import TokenVerifier
from lecture_assistant.core.deps import DbSession
from lecture_assistant.core.errors import AppError
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.lectures.router import UnknownLanguageError
from lecture_assistant.lectures.service import (
    LectureScope,
    authorize_lecture,
    lecture_scope,
)
from lecture_assistant.live.events import (
    EventBroker,
    EventBrokerUnavailable,
    cursor_in_bounds,
    valid_cursor,
)
from lecture_assistant.live.router import live_state
from lecture_assistant.live.schemas import LiveSnapshot
from lecture_assistant.policy import Action
from lecture_assistant.transcripts.translation import readable_language

router = APIRouter(prefix="/api/v1", tags=["live"])

HEARTBEAT_SECONDS = 15.0
AUTH_CHECK_SECONDS = 15.0
READ_BLOCK_MS = 1000
MAX_READ_EVENTS = 100


@dataclass(frozen=True)
class StreamAccess:
    lecture_id: uuid.UUID
    user_id: uuid.UUID
    token: str
    session_id: uuid.UUID | None
    expires_at: float | None
    scope: LectureScope
    language: str | None = None  # translations of other languages are not sent


def encode_event(event: str, data: dict[str, Any], cursor: str | None = None) -> str:
    """JSON escapes text newlines; only internal event names and Redis IDs frame SSE."""
    identity = f"id: {cursor}\n" if cursor is not None else ""
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"{identity}event: {event}\ndata: {body}\n\n"


async def stream_authorized(request: Request, access: StreamAccess) -> bool:
    """Re-read roles, account, membership, archive and logout state without caches."""
    verifier: TokenVerifier = request.app.state.token_verifier
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    try:
        await verifier.verify(access.token)
        async with sessionmaker() as db:
            principal = await load_principal(db, access.user_id)
            if principal is None or not principal.is_active:
                return False
            await authorize_lecture(
                db,
                principal,
                await db.get(Lecture, access.lecture_id),
                Action.LIVE_STATE_READ,
            )
            if access.session_id is not None:
                session = await db.get(UserSession, access.session_id)
                if session is None or session.ended_at is not None:
                    return False
    except (AppError, SQLAlchemyError):
        return False
    return True


async def snapshot(request: Request, access: StreamAccess) -> tuple[str, LiveSnapshot, bool]:
    """Take the cursor before reading Postgres, so concurrent finals replay safely.

    Redis failures clear the browser cursor. A later reconnect then takes a new
    snapshot, including finals committed while publication was unavailable.
    """
    broker: EventBroker = request.app.state.event_broker
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    available = True
    source: dict[str, Any] | None = None
    try:
        cursor = (await broker.bounds(access.lecture_id)).cursor
        source = await broker.source_status(access.lecture_id)
    except EventBrokerUnavailable:
        cursor, available = "", False
    async with sessionmaker() as db:
        state = await live_state(db, access.scope, after_seq=None, lang=access.language)
    result = LiveSnapshot(
        session=state.session, segments=state.segments, translations=state.translations
    )
    if state.session:
        result.source_status = state.session.status.value  # type: ignore[assignment] # live_state never returns an upload
        if state.session.status.value == "live":
            attached = (
                source
                and source.get("session_id") == str(state.session.id)
                and source.get("status") == "live"
            )
            result.source_status = "live" if attached else "reconnecting_source"
    return cursor, result, available


TRANSLATION_EVENTS = ("translation", "translation.failed")


def wanted(event: str, data: dict[str, Any], access: StreamAccess) -> bool:
    """Viewers receive only translations of the language they read."""
    return event not in TRANSLATION_EVENTS or (
        access.language is not None and data.get("lang") == access.language
    )


async def want_language(request: Request, access: StreamAccess) -> None:
    """Tell the ingest that someone reads this language (refreshed every 15 s)."""
    if access.language is None:
        return
    broker: EventBroker = request.app.state.event_broker
    ttl = request.app.state.settings.live_language_ttl_seconds
    # On an outage the snapshot path reports it; translation resumes with Redis.
    with contextlib.suppress(EventBrokerUnavailable):
        await broker.want_language(access.lecture_id, access.language, ttl)


def expired(access: StreamAccess) -> bool:
    return access.expires_at is not None and time.time() >= access.expires_at


def read_block_ms(access: StreamAccess) -> int:
    if access.expires_at is None:
        return READ_BLOCK_MS
    return max(1, min(READ_BLOCK_MS, int((access.expires_at - time.time()) * 1000)))


@dataclass
class StreamGuard:
    access: StreamAccess
    auth_at: float = 0

    async def allowed(self, request: Request) -> bool:
        if expired(self.access) or await request.is_disconnected():
            return False
        if time.monotonic() >= self.auth_at:
            if not await stream_authorized(request, self.access):
                return False
            self.auth_at = time.monotonic() + AUTH_CHECK_SECONDS
        return True


async def resume_cursor(
    broker: EventBroker, lecture_id: uuid.UUID, cursor: str | None, *, first_read: bool
) -> str | None:
    bounds = await broker.bounds(lecture_id)
    if cursor is None or (first_read and cursor == "0-0"):
        return cursor
    return cursor if cursor_in_bounds(cursor, bounds) else None


async def live_events(
    request: Request, access: StreamAccess, last_event_id: str | None
) -> AsyncIterator[str]:
    broker: EventBroker = request.app.state.event_broker
    cursor = last_event_id if last_event_id and valid_cursor(last_event_id) else None
    heartbeat_at = time.monotonic() + HEARTBEAT_SECONDS
    guard = StreamGuard(access)
    first_read = False
    await want_language(request, access)
    while await guard.allowed(request):
        now = time.monotonic()
        reconcile = now >= heartbeat_at
        try:
            cursor = await resume_cursor(broker, access.lecture_id, cursor, first_read=first_read)
            if cursor is None or reconcile:
                cursor, state, available = await snapshot(request, access)
                if not await guard.allowed(request):
                    return
                yield encode_event("snapshot", state.model_dump(mode="json"), cursor)
                if not available:
                    return
                first_read = True
            if reconcile:
                await want_language(request, access)
                yield encode_event("heartbeat", {"t": now_utc().isoformat()})
                heartbeat_at = time.monotonic() + HEARTBEAT_SECONDS
            events = await broker.read(
                access.lecture_id, cursor, block_ms=read_block_ms(access), count=MAX_READ_EVENTS
            )
            # Retention can advance while XREAD is blocked. Validate the original
            # cursor again before advancing it past a potentially missing prefix.
            if (
                await resume_cursor(broker, access.lecture_id, cursor, first_read=first_read)
                is None
            ):
                cursor = None
                continue
            first_read = first_read and not events
            for event in events:
                if not await guard.allowed(request):
                    return
                cursor = event.id
                if wanted(event.event, event.data, access):
                    yield encode_event(event.event, event.data, cursor)
        except EventBrokerUnavailable:
            # A cleared ID instructs the reader to snapshot again after Redis recovers.
            _cursor, state, _available = await snapshot(request, access)
            if await guard.allowed(request):
                yield encode_event("snapshot", state.model_dump(mode="json"), "")
            return


@router.get(
    "/lectures/{lecture_id}/live",
    operation_id="streamLiveLecture",
    response_class=StreamingResponse,
    # Register the snapshot type for generated clients; the wire body remains SSE.
    response_model=LiveSnapshot,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def stream_live_lecture(
    request: Request,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LIVE_STATE_READ))],
    claims: CurrentClaims,
    token: Annotated[str, Depends(bearer_token)],
    *,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    lang: Annotated[str | None, Query(max_length=12)] = None,
) -> StreamingResponse:
    """Read with a bearer-authenticated fetch; reconnect with the last Redis event ID.
    With `lang`, translations into that language are sent too (ADR 0025)."""
    if lang is not None and not await readable_language(db, lang):
        raise UnknownLanguageError()
    access = StreamAccess(
        lecture_id=scope.lecture.id,
        user_id=claims.user_id,
        token=token,
        session_id=getattr(request.state, "session_id", None),
        expires_at=claims.expires_at,
        scope=scope,
        language=lang,
    )
    # Yield dependencies otherwise stay alive until the response ends. Release the
    # connection now; snapshots and access refreshes open bounded sessions themselves.
    await db.close()
    return StreamingResponse(
        live_events(request, access, last_event_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
