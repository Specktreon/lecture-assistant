import pytest
from pydantic import ValidationError

from lecture_assistant.core.config import Environment, Settings
from tests.conftest import make_settings


def test_loads_values_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db:5432/app")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3000, https://app.example.org/")
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:54321/")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service")
    monkeypatch.setenv("HASH_SALT", "0123456789abcdef")

    settings = Settings(_env_file=None)

    assert settings.app_env is Environment.STAGING
    assert settings.log_level == "DEBUG"
    assert settings.cors_origins == ["http://localhost:3000", "https://app.example.org"]
    assert settings.auth_jwks_url == "http://127.0.0.1:54321/auth/v1/.well-known/jwks.json"
    assert settings.auth_issuer == "http://127.0.0.1:54321/auth/v1"


def test_hash_salt_must_be_long() -> None:
    with pytest.raises(ValidationError, match="hash_salt"):
        make_settings(hash_salt="short")


def test_missing_required_value_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)


def test_rejects_sync_database_driver() -> None:
    with pytest.raises(ValidationError, match="postgresql\\+asyncpg"):
        make_settings(database_url="postgresql://u:p@db:5432/app")


def test_rejects_non_redis_url() -> None:
    with pytest.raises(ValidationError, match="REDIS_URL"):
        make_settings(redis_url="http://redis:6379")


def test_settings_are_immutable() -> None:
    settings = make_settings()

    with pytest.raises(ValidationError):
        settings.log_level = "DEBUG"  # type: ignore[misc]
