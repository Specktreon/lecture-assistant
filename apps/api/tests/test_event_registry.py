import pytest
from pydantic import ValidationError

from lecture_assistant.analytics.registry import REGISTRY, Category


def test_auth_events_are_server_only() -> None:
    for definition in REGISTRY.values():
        if definition.category is Category.AUTH:
            assert not definition.from_client, definition.name


def test_unknown_properties_are_dropped() -> None:
    props = REGISTRY["notes.read"].props.model_validate(
        {"seconds": 40, "scroll_pct": 80, "text": "the transcript says..."}
    )
    assert props.model_dump() == {"seconds": 40, "scroll_pct": 80}


@pytest.mark.parametrize(
    "properties",
    [
        {"from": "en", "to": "a long free text value", "context": "live"},
        {"from": "en", "to": "fr", "context": "anything"},
        {"to": "fr", "context": "live"},
    ],
)
def test_invalid_properties_are_rejected(properties: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        REGISTRY["transcript.language_changed"].props.model_validate(properties)


def test_language_change_keeps_from_alias() -> None:
    props = REGISTRY["transcript.language_changed"].props.model_validate(
        {"from": "en", "to": "zh-Hans", "context": "live"}
    )
    assert props.model_dump(by_alias=True) == {"from": "en", "to": "zh-Hans", "context": "live"}


def test_login_failed_needs_a_hash_not_an_email() -> None:
    with pytest.raises(ValidationError):
        REGISTRY["auth.login_failed"].props.model_validate(
            {"email_hash": "ada@example.org", "reason": "invalid_credentials"}
        )
