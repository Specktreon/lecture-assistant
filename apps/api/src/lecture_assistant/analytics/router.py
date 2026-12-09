"""`POST /api/v1/events`: batched client analytics.

Up to 50 events per call, 60 calls per minute per user. Each event is validated against
its registered schema; unknown events, server-only events, invalid properties and events
outside the accepted time window are dropped. Duplicates (same `event_id`) are ignored.
"""

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics import activity, reports
from lecture_assistant.analytics.models import AnalyticsEvent
from lecture_assistant.analytics.registry import REGISTRY
from lecture_assistant.analytics.schemas import AnalyticsDashboard, MyActivity
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.auth.deps import authorize, get_principal
from lecture_assistant.auth.tokens import TokenVerifier
from lecture_assistant.core.deps import DbSession, RateLimiterDep, SettingsDep
from lecture_assistant.core.errors import AppError, ForbiddenError
from lecture_assistant.core.ratelimit import RateLimiter, enforce
from lecture_assistant.policy import Action, Principal, can

MAX_BATCH = 50
EVENTS_RATE_LIMIT = 60  # per user per minute
MAX_AGE = timedelta(days=7)  # older events would land in a dropped partition window
MAX_SKEW = timedelta(minutes=5)
MAX_BEACON_BYTES = 64 * 1024

router = APIRouter(prefix="/api/v1", tags=["analytics"])

# ULID (26 Crockford base32 chars) or UUID: both are random client ids, never free text.
EventId = Annotated[
    str,
    StringConstraints(
        pattern=r"^([0-9A-HJKMNP-TV-Z]{26}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$"
    ),
]
ShortCode = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{1,32}$")]


class ClientInfo(BaseModel):
    surface: Literal["web", "recorder"] = "web"
    app_version: ShortCode | None = None
    ua_family: ShortCode | None = None


class EventIn(BaseModel):
    event_id: EventId
    event_name: Annotated[str, StringConstraints(max_length=64)]
    occurred_at: datetime
    course_id: uuid.UUID | None = None
    lecture_id: uuid.UUID | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    client: ClientInfo | None = None


class EventBatch(BaseModel):
    events: Annotated[list[EventIn], Field(min_length=1, max_length=MAX_BATCH)]


class EventBatchResult(BaseModel):
    accepted: int
    dropped: int


@router.post("/events", status_code=status.HTTP_202_ACCEPTED, operation_id="createEvents")
async def create_events(
    request: Request,
    body: EventBatch,
    db: DbSession,
    limiter: RateLimiterDep,
    principal: Annotated[Principal, Depends(authorize(Action.EVENTS_CREATE))],
) -> EventBatchResult:
    return await _store(request, db, limiter, principal, body)


class BeaconPayload(BaseModel):
    access_token: Annotated[str, StringConstraints(max_length=8192)]
    events: Annotated[list[Any], Field(max_length=MAX_BATCH)]


class PayloadTooLargeError(AppError):
    status = 413
    code = "payload-too-large"
    title = "Payload too large"


@router.post(
    "/events/beacon",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="createEventsBeacon",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"text/plain": {"schema": BeaconPayload.model_json_schema()}},
        }
    },
)
async def create_events_beacon(
    request: Request, db: DbSession, limiter: RateLimiterDep
) -> EventBatchResult:
    """Same as `POST /events`, for `navigator.sendBeacon` on page hide.

    Beacons cannot set an Authorization header, so the access token travels in the body.
    The body is sent as text/plain (a CORS-safelisted type, no preflight) holding JSON.
    """
    raw = await request.body()
    if len(raw) > MAX_BEACON_BYTES:
        raise PayloadTooLargeError()
    try:
        payload = BeaconPayload.model_validate_json(raw)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_input=False)) from exc
    verifier: TokenVerifier = request.app.state.token_verifier
    claims = await verifier.verify(payload.access_token)
    principal = await get_principal(request, db, claims)
    if not can(principal, Action.EVENTS_CREATE):
        raise ForbiddenError()
    try:
        batch = EventBatch.model_validate({"events": payload.events})
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_input=False)) from exc
    return await _store(request, db, limiter, principal, batch)


create_events_beacon.policy_action = Action.EVENTS_CREATE  # type: ignore[attr-defined]


async def _store(
    request: Request,
    db: AsyncSession,
    limiter: RateLimiter,
    principal: Principal,
    body: EventBatch,
) -> EventBatchResult:
    await enforce(limiter, f"events:{principal.id}", EVENTS_RATE_LIMIT)
    now = now_utc()
    session_id: uuid.UUID | None = getattr(request.state, "session_id", None)
    rows: list[dict[str, Any]] = []
    for event in body.events:
        definition = REGISTRY.get(event.event_name)
        if definition is None or not definition.from_client:
            continue
        occurred_at = event.occurred_at
        if occurred_at.tzinfo is None or not now - MAX_AGE <= occurred_at <= now + MAX_SKEW:
            continue
        try:
            props = definition.props.model_validate(event.properties)
        except ValidationError:
            continue
        rows.append(
            {
                "event_id": event.event_id,
                "occurred_at": occurred_at,
                "event_name": definition.name,
                "category": definition.category.value,
                "user_id": principal.id,
                "session_id": session_id,
                "course_id": event.course_id,
                "lecture_id": event.lecture_id,
                "properties": props.model_dump(mode="json", by_alias=True, exclude_none=True),
                "client": event.client.model_dump(exclude_none=True) if event.client else None,
            }
        )
    if rows:
        await db.execute(
            insert(AnalyticsEvent)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["event_id", "occurred_at"])
        )
        await db.commit()
    return EventBatchResult(accepted=len(rows), dropped=len(body.events) - len(rows))


@router.get("/admin/analytics/dashboard", operation_id="getAnalyticsDashboard", tags=["admin"])
async def get_dashboard(
    db: DbSession,
    settings: SettingsDep,
    _admin: Annotated[Principal, Depends(authorize(Action.ADMIN_ANALYTICS_READ))],
    days: Annotated[int, Query(ge=7, le=365)] = 30,
) -> AnalyticsDashboard:
    """Dashboard figures for the last `days` local days, from the rollups only."""
    return await reports.dashboard(db, days, settings.analytics_timezone)


@router.get("/me/activity", operation_id="getMyActivity", tags=["me"])
async def get_my_activity(
    db: DbSession,
    settings: SettingsDep,
    principal: Annotated[Principal, Depends(authorize(Action.ME_ACTIVITY_READ))],
) -> MyActivity:
    return await activity.my_activity(db, principal.id, settings.analytics_timezone, now_utc())


@router.get(
    "/me/activity/export",
    operation_id="exportMyActivity",
    tags=["me"],
    responses={200: {"content": {"application/json": {"schema": {"type": "object"}}}}},
)
async def export_my_activity(
    db: DbSession,
    principal: Annotated[Principal, Depends(authorize(Action.ME_ACTIVITY_READ))],
) -> JSONResponse:
    """Download everything analytics holds about me (events and flashcard ratings)."""
    data = await activity.export(db, principal.id, now_utc())
    return JSONResponse(
        data,
        headers={"Content-Disposition": 'attachment; filename="my-activity.json"'},
    )
