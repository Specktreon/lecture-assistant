"""Admin request and response bodies."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from lecture_assistant.auth.models import Role, UserStatus
from lecture_assistant.auth.schemas import Email


class AdminUser(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    status: UserStatus
    roles: list[Role]
    created_at: datetime
    last_login_at: datetime | None


class AdminUserList(BaseModel):
    items: list[AdminUser]
    total: int


class UpdateUserRequest(BaseModel):
    status: UserStatus


class CreateInvitationRequest(BaseModel):
    email: Email
    role: Literal[Role.TEACHER, Role.ADMIN]


InvitationStatus = Literal["pending", "accepted", "expired"]


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role: Role
    status: InvitationStatus
    invited_by: uuid.UUID | None
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None


class InvitationList(BaseModel):
    items: list[InvitationOut]


class AuditEntry(BaseModel):
    id: int
    actor_id: uuid.UUID | None
    actor_email: str | None
    action: str
    target_type: str
    target_id: str
    before: Any | None
    after: Any | None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEntry]
    next_before_id: int | None
