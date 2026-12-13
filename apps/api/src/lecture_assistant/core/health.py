"""Liveness endpoint shared by the HTTP processes (api, ingest).

`/healthz` answers "is this process up", nothing more. It does not check Postgres or
Redis, so a database outage does not make the orchestrator restart healthy processes.

`/readyz` also runs `SELECT 1` against Postgres. The free hosting keep-alive calls it
daily, so the free Supabase project sees activity and never pauses (ADR 0031).
"""

from importlib.metadata import version
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from lecture_assistant.core.errors import UpstreamUnavailableError

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str


@router.get("/healthz", operation_id="getHealth", summary="Liveness check")
async def get_health(request: Request) -> HealthResponse:
    service: str = request.app.state.service_name
    return HealthResponse(status="ok", service=service, version=version("lecture-assistant"))


class ReadyResponse(BaseModel):
    status: Literal["ready"]
    service: str


@router.get(
    "/readyz",
    operation_id="getReadiness",
    summary="Readiness check (database reachable)",
    responses={503: {"description": "The database is unreachable"}},
)
async def get_readiness(request: Request) -> ReadyResponse:
    try:
        async with request.app.state.sessionmaker() as db:
            await db.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        raise UpstreamUnavailableError() from exc
    return ReadyResponse(status="ready", service=request.app.state.service_name)
