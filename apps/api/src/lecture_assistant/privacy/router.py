"""`GET /me/export` and `DELETE /me` (blueprint section 9, ADR 0029)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from lecture_assistant.analytics.service import now_utc
from lecture_assistant.audit.service import record_audit
from lecture_assistant.auth.deps import authorize
from lecture_assistant.auth.models import User
from lecture_assistant.auth.provider import AuthFailure, AuthProviderError
from lecture_assistant.auth.router import AuthProviderDep, AuthRateLimit
from lecture_assistant.auth.service import RoleCache
from lecture_assistant.core.deps import DbSession, SettingsDep
from lecture_assistant.core.errors import AppError, ConflictError, UnauthorizedError
from lecture_assistant.policy import Action, Principal
from lecture_assistant.privacy.service import erase_user, export_user, is_last_admin

router = APIRouter(prefix="/api/v1", tags=["me"])


class WrongPasswordError(AppError):
    status = 403
    code = "wrong-password"
    title = "The password is incorrect"


class LastAdminError(ConflictError):
    code = "last-admin"
    title = "The last admin cannot delete their account; make someone else admin first"


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)


@router.get(
    "/me/export",
    operation_id="exportMyData",
    responses={200: {"content": {"application/json": {"schema": {"type": "object"}}}}},
)
async def export_my_data(
    db: DbSession,
    principal: Annotated[Principal, Depends(authorize(Action.ME_EXPORT))],
) -> JSONResponse:
    """Download everything the platform stores about me, as JSON."""
    user = await db.get(User, principal.id)
    if user is None:  # pragma: no cover - authorize loaded the user
        raise UnauthorizedError()
    data = await export_user(db, user, now_utc())
    return JSONResponse(
        data, headers={"Content-Disposition": 'attachment; filename="my-data.json"'}
    )


@router.delete(
    "/me",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteMyAccount",
    dependencies=[AuthRateLimit],
)
async def delete_my_account(
    request: Request,
    body: DeleteAccountRequest,
    db: DbSession,
    settings: SettingsDep,
    provider: AuthProviderDep,
    principal: Annotated[Principal, Depends(authorize(Action.ME_DELETE))],
) -> None:
    """Delete my account and personal data for good, after checking my password.

    Course content I created as a teacher stays with the course."""
    user = await db.get(User, principal.id, with_for_update=True)
    if user is None:  # pragma: no cover - authorize loaded the user
        raise UnauthorizedError()
    try:
        await provider.sign_in(user.email, body.password)
    except AuthProviderError as exc:
        if exc.failure is AuthFailure.INVALID_CREDENTIALS:
            raise WrongPasswordError() from exc
        raise
    if await is_last_admin(db, user.id):
        raise LastAdminError()
    # Pseudonymous: the audit row keeps the id, never the email or name.
    record_audit(
        db,
        actor_id=None,
        action="user.deleted",
        target_type="user",
        target_id=user.id,
        after={"by": "self"},
        request=request,
        settings=settings,
    )
    await erase_user(db, user)
    # The auth account goes last, inside the transaction: if it fails, nothing is lost.
    await provider.delete_user(principal.id)
    await db.commit()
    cache: RoleCache = request.app.state.role_cache
    cache.invalidate(principal.id)
