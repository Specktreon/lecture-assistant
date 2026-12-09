"""Users and roles: provisioning on first verified login, role cache, role changes."""

import time
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.service import now_utc, record_server_event
from lecture_assistant.audit.models import AuditLog
from lecture_assistant.audit.service import record_audit
from lecture_assistant.auth.models import Invitation, Role, User, UserRole, UserStatus
from lecture_assistant.auth.tokens import TokenClaims
from lecture_assistant.policy import Principal


@dataclass
class _Cached:
    principal: Principal
    expires_at: float


class RoleCache:
    """Per-process cache of roles and status (blueprint: roles re-read at most every 60 s).

    Changes made by this process invalidate immediately; other processes catch up within
    the TTL.
    """

    def __init__(self, ttl_seconds: int) -> None:
        self._ttl = ttl_seconds
        self._entries: dict[uuid.UUID, _Cached] = {}

    def get(self, user_id: uuid.UUID) -> Principal | None:
        entry = self._entries.get(user_id)
        if entry is None or entry.expires_at < time.monotonic():
            return None
        return entry.principal

    def put(self, principal: Principal) -> None:
        if self._ttl > 0:
            self._entries[principal.id] = _Cached(principal, time.monotonic() + self._ttl)

    def invalidate(self, user_id: uuid.UUID) -> None:
        self._entries.pop(user_id, None)


async def load_principal(db: AsyncSession, user_id: uuid.UUID) -> Principal | None:
    user = await db.get(User, user_id)
    if user is None:
        return None
    roles = await db.scalars(select(UserRole.role).where(UserRole.user_id == user_id))
    return Principal(
        id=user.id,
        email=user.email,
        roles=frozenset(Role(r) for r in roles),
        status=UserStatus(user.status),
    )


async def pending_invitation(db: AsyncSession, email: str) -> Invitation | None:
    return await db.scalar(
        select(Invitation)
        .where(
            func.lower(Invitation.email) == email.lower(),
            Invitation.accepted_at.is_(None),
            Invitation.expires_at > now_utc(),
        )
        .order_by(Invitation.created_at.desc())
        .limit(1)
    )


async def provision_user(db: AsyncSession, claims: TokenClaims) -> bool:
    """Create the `users` row on the first verified request. Returns True if created.

    Self-registered users become students. Invited users get their role when they accept
    the invitation, so they get no role here. An erased account is never recreated from
    a token issued before its deletion (ADR 0029).
    """
    erased = await db.scalar(
        select(AuditLog.id)
        .where(
            AuditLog.target_type == "user",
            AuditLog.target_id == str(claims.user_id),
            AuditLog.action == "user.deleted",
        )
        .limit(1)
    )
    if erased is not None:
        return False
    created = await db.scalar(
        insert(User)
        .values(id=claims.user_id, email=claims.email, full_name=claims.full_name)
        .on_conflict_do_nothing(index_elements=["id"])
        .returning(User.id)
    )
    if created is None:
        return False
    invited = await pending_invitation(db, claims.email) is not None
    record_audit(
        db,
        actor_id=claims.user_id,
        action="user.created",
        target_type="user",
        target_id=claims.user_id,
        after={"via": "invitation" if invited else "self_registration"},
    )
    if not invited:
        await grant_role(db, claims.user_id, Role.STUDENT, actor_id=None)
        record_server_event(db, "auth.email_verified", user_id=claims.user_id)
    return True


async def grant_role(
    db: AsyncSession, user_id: uuid.UUID, role: Role, *, actor_id: uuid.UUID | None
) -> bool:
    """Grant a role (idempotent) and audit it. Returns True if it was new."""
    granted = await db.scalar(
        insert(UserRole)
        .values(user_id=user_id, role=role.value, granted_by=actor_id)
        .on_conflict_do_nothing()
        .returning(UserRole.role)
    )
    if granted is None:
        return False
    record_audit(
        db,
        actor_id=actor_id,
        action="role.granted",
        target_type="user",
        target_id=user_id,
        after={"role": role.value},
    )
    return True
