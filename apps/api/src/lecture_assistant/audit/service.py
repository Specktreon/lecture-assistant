"""Write audit rows in the caller's transaction (commit together with the change)."""

import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.audit.models import AuditLog
from lecture_assistant.core.config import Settings
from lecture_assistant.core.deps import client_ip
from lecture_assistant.core.hashing import keyed_hash
from lecture_assistant.core.logging import request_id_var


def record_audit(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    target_type: str,
    target_id: str | uuid.UUID,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    request: Request | None = None,
    settings: Settings | None = None,
) -> AuditLog:
    ip_hash = None
    if request is not None and settings is not None:
        ip_hash = keyed_hash(settings.hash_salt.get_secret_value(), client_ip(request))
    row = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        before=before,
        after=after,
        ip_hash=ip_hash,
        request_id=request_id_var.get(),
    )
    session.add(row)
    return row
