"""Event catalogue (blueprint section 11). One Pydantic schema per event.

Unknown property keys are dropped. Properties are enums, numbers, booleans or short
codes: never free text, so transcript content cannot reach analytics.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

LanguageCode = Annotated[str, Field(pattern=r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$", max_length=12)]


class Category(StrEnum):
    AUTH = "auth"
    USAGE = "usage"
    ENGAGEMENT = "engagement"
    TEACHER = "teacher"
    AI = "ai"


class Props(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class NoProps(Props):
    pass


class LoginFailedProps(Props):
    email_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    reason: Literal[
        "invalid_credentials", "email_not_confirmed", "user_banned", "rate_limited", "other"
    ]


class SessionEndedProps(Props):
    reason: Literal["logout", "timeout"]
    duration_s: Annotated[int, Field(ge=0)]


class LiveContextProps(Props):
    language: LanguageCode | None = None


class LanguageChangedProps(Props):
    from_: Annotated[LanguageCode, Field(alias="from")]
    to: LanguageCode
    context: Literal["live", "transcript", "notes"]

    model_config = ConfigDict(extra="ignore", frozen=True, populate_by_name=True)


class HeartbeatProps(Props):
    visible_s: Annotated[int, Field(ge=0, le=120)]
    language: LanguageCode | None = None


class NotesReadProps(Props):
    seconds: Annotated[int, Field(ge=0, le=86_400)]
    scroll_pct: Annotated[int, Field(ge=0, le=100)]


class CourseJoinedProps(Props):
    via: Literal["code", "link"]


@dataclass(frozen=True)
class EventDef:
    name: str
    category: Category
    props: type[Props]
    from_client: bool


_DEFS = [
    # auth: server only
    EventDef("auth.registered", Category.AUTH, NoProps, from_client=False),
    EventDef("auth.email_verified", Category.AUTH, NoProps, from_client=False),
    EventDef("auth.login_succeeded", Category.AUTH, NoProps, from_client=False),
    EventDef("auth.login_failed", Category.AUTH, LoginFailedProps, from_client=False),
    EventDef("auth.logout", Category.AUTH, NoProps, from_client=False),
    EventDef("session.started", Category.AUTH, NoProps, from_client=False),
    EventDef("session.ended", Category.AUTH, SessionEndedProps, from_client=False),
    # courses and lectures: server only
    EventDef("course.joined", Category.USAGE, CourseJoinedProps, from_client=False),
    EventDef("lecture.created", Category.TEACHER, NoProps, from_client=False),
    EventDef("transcript.segment_corrected", Category.TEACHER, NoProps, from_client=False),
    # usage: client, batched
    EventDef("course.opened", Category.USAGE, NoProps, from_client=True),
    EventDef("lecture.opened", Category.USAGE, NoProps, from_client=True),
    EventDef("live.joined", Category.USAGE, LiveContextProps, from_client=True),
    EventDef("live.left", Category.USAGE, LiveContextProps, from_client=True),
    EventDef("live.heartbeat", Category.USAGE, HeartbeatProps, from_client=True),
    EventDef("transcript.language_changed", Category.USAGE, LanguageChangedProps, True),
    EventDef("transcript.viewed", Category.USAGE, LiveContextProps, from_client=True),
    EventDef("notes.opened", Category.USAGE, NoProps, from_client=True),
    EventDef("summary.viewed", Category.USAGE, NoProps, from_client=True),
    EventDef("flashcards.opened", Category.USAGE, NoProps, from_client=True),
    # engagement: client for reading
    EventDef("notes.read", Category.ENGAGEMENT, NotesReadProps, from_client=True),
]

REGISTRY: dict[str, EventDef] = {d.name: d for d in _DEFS}
