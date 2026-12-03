"""Liveness endpoint shared by the HTTP processes (api, ingest).

`/healthz` answers "is this process up", nothing more. It does not check Postgres or
Redis, so a database outage does not make the orchestrator restart healthy processes.
"""

from importlib.metadata import version
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str


@router.get("/healthz", operation_id="getHealth", summary="Liveness check")
async def get_health(request: Request) -> HealthResponse:
    service: str = request.app.state.service_name
    return HealthResponse(status="ok", service=service, version=version("lecture-assistant"))
