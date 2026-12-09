"""Admin retention settings (blueprint X2, ADR 0029)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from lecture_assistant.auth.deps import authorize
from lecture_assistant.core.deps import DbSession, SettingsDep
from lecture_assistant.policy import Action, Principal
from lecture_assistant.retention.service import RetentionPolicy, load_policy, save_policy

router = APIRouter(prefix="/api/v1/admin/settings", tags=["admin"])


@router.get("/retention", operation_id="getRetentionSettings")
async def get_retention(
    db: DbSession,
    _admin: Annotated[Principal, Depends(authorize(Action.ADMIN_SETTINGS_READ))],
) -> RetentionPolicy:
    return await load_policy(db)


@router.put("/retention", operation_id="updateRetentionSettings")
async def update_retention(
    request: Request,
    body: RetentionPolicy,
    db: DbSession,
    settings: SettingsDep,
    admin: Annotated[Principal, Depends(authorize(Action.ADMIN_SETTINGS_UPDATE))],
) -> RetentionPolicy:
    """Change how long audio and raw analytics are kept. Applies to existing data at
    the next daily run."""
    await save_policy(db, body, actor_id=admin.id, request=request, settings=settings)
    return await load_policy(db)
