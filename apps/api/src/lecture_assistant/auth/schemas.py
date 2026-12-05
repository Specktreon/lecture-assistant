"""Request and response bodies for auth and profile endpoints."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from lecture_assistant.auth.models import Role

Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    ),
]
# Matches Supabase Auth `minimum_password_length` (infra/supabase/config.toml).
Password = Annotated[str, StringConstraints(min_length=10, max_length=72)]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class SignUpRequest(BaseModel):
    full_name: FullName
    email: Email
    password: Password


class LoginRequest(BaseModel):
    email: Email
    password: Annotated[str, StringConstraints(min_length=1, max_length=72)]


class RefreshRequest(BaseModel):
    refresh_token: Annotated[str, StringConstraints(min_length=1, max_length=512)]


class ForgotPasswordRequest(BaseModel):
    email: Email


class ResetPasswordRequest(BaseModel):
    password: Password


class AcceptInvitationRequest(BaseModel):
    token: Annotated[str, StringConstraints(min_length=16, max_length=128)]
    full_name: FullName
    password: Password


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - OAuth token type, not a secret


class AcceptedResponse(BaseModel):
    status: Literal["accepted"] = "accepted"


class MeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    preferred_language: str
    roles: list[Role]
    created_at: datetime


class UpdateMeRequest(BaseModel):
    full_name: FullName | None = None
    preferred_language: Annotated[str, StringConstraints(max_length=12)] | None = None


class LanguageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    native_name: str
    rtl: bool
    enabled_for_live: bool


class LanguagesResponse(BaseModel):
    items: list[LanguageResponse] = Field(default_factory=list)
