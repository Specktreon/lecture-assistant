"""Admin endpoints: users, roles, account status, invitations, audit log.

Every change writes an `audit_log` row in the same transaction.
"""

import secrets
import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.admin.schemas import (
    AdminUser,
    AdminUserList,
    AuditEntry,
    AuditPage,
    CreateInvitationRequest,
    InvitationList,
    InvitationOut,
    InvitationStatus,
    UpdateUserRequest,
)
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.audit.models import AuditLog
from lecture_assistant.audit.service import record_audit
from lecture_assistant.auth.deps import authorize
from lecture_assistant.auth.models import Invitation, Role, User, UserRole, UserStatus
from lecture_assistant.auth.provider import AuthFailure, AuthProviderError
from lecture_assistant.auth.router import AuthProviderDep
from lecture_assistant.auth.service import RoleCache, grant_role, pending_invitation
from lecture_assistant.core.deps import DbSession, SettingsDep
from lecture_assistant.core.errors import ConflictError, NotFoundError
from lecture_assistant.core.hashing import token_hash
from lecture_assistant.policy import Action, Principal

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class SelfLockoutError(ConflictError):
    code = "self-lockout"
    title = "You cannot remove your own admin access"


class UserExistsError(ConflictError):
    code = "user-exists"
    title = "A user with this email already exists; grant the role instead"


class AlreadyInvitedError(ConflictError):
    code = "already-invited"
    title = "This email already has a pending invitation"


def _cache(request: Request) -> RoleCache:
    cache: RoleCache = request.app.state.role_cache
    return cache


async def _roles_by_user(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[Role]]:
    result: dict[uuid.UUID, list[Role]] = {i: [] for i in ids}
    if ids:
        rows = await db.execute(
            select(UserRole.user_id, UserRole.role).where(UserRole.user_id.in_(ids))
        )
        for user_id, role in rows:
            result[user_id].append(Role(role))
    return {k: sorted(v) for k, v in result.items()}


def _admin_user(user: User, roles: list[Role]) -> AdminUser:
    return AdminUser(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        status=UserStatus(user.status),
        roles=roles,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


async def _load_user(db: AsyncSession, user_id: uuid.UUID) -> AdminUser:
    user = await db.get(User, user_id, populate_existing=True)
    if user is None:
        raise NotFoundError()
    roles = await _roles_by_user(db, [user.id])
    return _admin_user(user, roles[user.id])


@router.get("/users", operation_id="adminListUsers")
async def list_users(
    db: DbSession,
    _admin: Annotated[Principal, Depends(authorize(Action.ADMIN_USERS_LIST))],
    q: Annotated[str | None, Query(max_length=100)] = None,
    role: Role | None = None,
    user_status: Annotated[UserStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminUserList:
    query = select(User)
    if q:
        pattern = f"%{q.strip().lower().replace('%', r'\%').replace('_', r'\_')}%"
        query = query.where(
            or_(func.lower(User.email).like(pattern), func.lower(User.full_name).like(pattern))
        )
    if role is not None:
        query = query.where(
            User.id.in_(select(UserRole.user_id).where(UserRole.role == role.value))
        )
    if user_status is not None:
        query = query.where(User.status == user_status.value)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    users = list(
        await db.scalars(
            query.order_by(User.created_at.desc(), User.id).limit(limit).offset(offset)
        )
    )
    roles = await _roles_by_user(db, [u.id for u in users])
    return AdminUserList(items=[_admin_user(u, roles[u.id]) for u in users], total=total)


@router.patch("/users/{user_id}", operation_id="adminUpdateUser")
async def update_user(
    request: Request,
    user_id: uuid.UUID,
    body: UpdateUserRequest,
    db: DbSession,
    settings: SettingsDep,
    provider: AuthProviderDep,
    admin: Annotated[Principal, Depends(authorize(Action.ADMIN_USERS_UPDATE))],
) -> AdminUser:
    """Disable or enable an account. Disabled users cannot sign in or call the API."""
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise NotFoundError()
    if user.id == admin.id and body.status is UserStatus.DISABLED:
        raise SelfLockoutError()
    if user.status != body.status.value:
        before = user.status
        await provider.set_banned(user.id, body.status is UserStatus.DISABLED)
        user.status = body.status.value
        record_audit(
            db,
            actor_id=admin.id,
            action="user.disabled" if body.status is UserStatus.DISABLED else "user.enabled",
            target_type="user",
            target_id=user.id,
            before={"status": before},
            after={"status": body.status.value},
            request=request,
            settings=settings,
        )
        await db.commit()
        _cache(request).invalidate(user.id)
    return await _load_user(db, user_id)


@router.put("/users/{user_id}/roles/{role}", operation_id="adminGrantRole")
async def grant(
    request: Request,
    user_id: uuid.UUID,
    role: Role,
    db: DbSession,
    admin: Annotated[Principal, Depends(authorize(Action.ADMIN_ROLES_GRANT))],
) -> AdminUser:
    if await db.get(User, user_id) is None:
        raise NotFoundError()
    if await grant_role(db, user_id, role, actor_id=admin.id):
        await db.commit()
        _cache(request).invalidate(user_id)
    return await _load_user(db, user_id)


@router.delete("/users/{user_id}/roles/{role}", operation_id="adminRevokeRole")
async def revoke(
    request: Request,
    user_id: uuid.UUID,
    role: Role,
    db: DbSession,
    admin: Annotated[Principal, Depends(authorize(Action.ADMIN_ROLES_REVOKE))],
) -> AdminUser:
    if await db.get(User, user_id) is None:
        raise NotFoundError()
    if user_id == admin.id and role is Role.ADMIN:
        raise SelfLockoutError()
    removed = await db.scalar(
        delete(UserRole)
        .where(UserRole.user_id == user_id, UserRole.role == role.value)
        .returning(UserRole.role)
    )
    if removed is not None:
        record_audit(
            db,
            actor_id=admin.id,
            action="role.revoked",
            target_type="user",
            target_id=user_id,
            before={"role": role.value},
        )
        await db.commit()
        _cache(request).invalidate(user_id)
    return await _load_user(db, user_id)


def _invitation_status(inv: Invitation) -> InvitationStatus:
    if inv.accepted_at is not None:
        return "accepted"
    return "expired" if inv.expires_at <= now_utc() else "pending"


def _invitation_out(inv: Invitation) -> InvitationOut:
    return InvitationOut(
        id=inv.id,
        email=inv.email,
        role=Role(inv.role),
        status=_invitation_status(inv),
        invited_by=inv.invited_by,
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        accepted_at=inv.accepted_at,
    )


@router.get("/invitations", operation_id="adminListInvitations")
async def list_invitations(
    db: DbSession,
    _admin: Annotated[Principal, Depends(authorize(Action.ADMIN_INVITATIONS_LIST))],
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> InvitationList:
    rows = await db.scalars(select(Invitation).order_by(Invitation.created_at.desc()).limit(limit))
    return InvitationList(items=[_invitation_out(r) for r in rows])


@router.post(
    "/invitations", status_code=status.HTTP_201_CREATED, operation_id="adminCreateInvitation"
)
async def create_invitation(
    request: Request,
    body: CreateInvitationRequest,
    db: DbSession,
    settings: SettingsDep,
    provider: AuthProviderDep,
    admin: Annotated[Principal, Depends(authorize(Action.ADMIN_INVITATIONS_CREATE))],
) -> InvitationOut:
    """Invite a teacher or admin by email (Supabase invite flow). The role is granted
    when the invitee sets a password on the accept-invite page."""
    if await db.scalar(select(User.id).where(func.lower(User.email) == body.email)):
        raise UserExistsError()
    if await pending_invitation(db, body.email) is not None:
        raise AlreadyInvitedError()

    token = secrets.token_urlsafe(32)
    invitation = Invitation(
        email=body.email,
        role=body.role.value,
        token_hash=token_hash(token),
        invited_by=admin.id,
        expires_at=now_utc() + timedelta(days=settings.invitation_ttl_days),
    )
    db.add(invitation)
    await db.flush()
    try:
        await provider.invite(body.email, f"{settings.app_base_url}/accept-invite?token={token}")
    except AuthProviderError as exc:
        await db.rollback()
        if exc.failure is AuthFailure.USER_EXISTS:
            raise UserExistsError() from exc
        raise
    record_audit(
        db,
        actor_id=admin.id,
        action="invitation.created",
        target_type="invitation",
        target_id=invitation.id,
        after={"email": body.email, "role": body.role.value},
        request=request,
        settings=settings,
    )
    await db.commit()
    await db.refresh(invitation)
    return _invitation_out(invitation)


@router.get("/audit-log", operation_id="adminListAuditLog")
async def list_audit_log(
    db: DbSession,
    _admin: Annotated[Principal, Depends(authorize(Action.ADMIN_AUDIT_READ))],
    target_type: Annotated[str | None, Query(max_length=40)] = None,
    target_id: Annotated[str | None, Query(max_length=64)] = None,
    actor_id: uuid.UUID | None = None,
    action: Annotated[str | None, Query(max_length=60)] = None,
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> AuditPage:
    """Newest first. Page with `before_id` = the previous page's `next_before_id`."""
    query = (
        select(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .order_by(AuditLog.id.desc())
        .limit(limit + 1)
    )
    if target_type:
        query = query.where(AuditLog.target_type == target_type)
    if target_id:
        query = query.where(AuditLog.target_id == target_id)
    if actor_id:
        query = query.where(AuditLog.actor_id == actor_id)
    if action:
        query = query.where(AuditLog.action == action)
    if before_id:
        query = query.where(AuditLog.id < before_id)
    rows = (await db.execute(query)).all()
    items = [
        AuditEntry(
            id=row.id,
            actor_id=row.actor_id,
            actor_email=email,
            action=row.action,
            target_type=row.target_type,
            target_id=row.target_id,
            before=row.before,
            after=row.after,
            created_at=row.created_at,
        )
        for row, email in rows[:limit]
    ]
    return AuditPage(items=items, next_before_id=items[-1].id if len(rows) > limit else None)
