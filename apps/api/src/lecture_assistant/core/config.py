"""Application settings, loaded only from environment variables.

Every value is documented in the repository's `.env.example`. A missing or invalid
required value fails at startup, never at first use.
"""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    CI = "ci"
    STAGING = "staging"
    PRODUCTION = "production"


LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Local runs from apps/api or the repo root pick up the root .env; containers
        # and CI pass real environment variables, which always take precedence.
        env_file=("../../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    app_env: Environment = Environment.LOCAL
    log_level: LogLevel = "INFO"

    database_url: str = Field(
        description="SQLAlchemy async URL, e.g. postgresql+asyncpg://user:pass@host:5432/db",
    )
    # Connections each process (api, ingest, worker) may hold: pool size plus overflow.
    # Supabase's free session pooler accepts 15 clients in total (ADR 0031).
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    redis_url: str = Field(description="Redis URL, e.g. redis://localhost:6379/0")

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        description="Comma-separated browser origins allowed to call the API.",
    )

    # Supabase Auth (GoTrue). Browsers never call it directly: the API does (ADR 0011).
    supabase_url: str = Field(description="Supabase base URL, e.g. http://127.0.0.1:54321")
    # Public URL Supabase puts in the token `iss` claim, when the API reaches Supabase
    # through another address (containers use host.docker.internal).
    supabase_public_url: str | None = None
    supabase_anon_key: SecretStr = Field(description="Publishable (anon) API key")
    supabase_service_role_key: SecretStr = Field(description="Secret (service_role) API key")
    auth_jwt_audience: str = "authenticated"
    # Web app origin, used in links inside verification, reset and invite emails.
    app_base_url: str = "http://localhost:3000"
    # Secret salt for pseudonymous hashes (failed-login email hash, audit IP hash).
    hash_salt: SecretStr = Field(min_length=16)
    roles_cache_seconds: int = Field(default=60, ge=0)
    invitation_ttl_days: int = Field(default=7, ge=1)
    # Sign-in, sign-up, reset and invitation calls per IP per minute (blueprint section 9).
    # Raised only for end-to-end runs, where every journey comes from one address.
    auth_rate_limit_per_minute: int = Field(default=10, ge=1)

    # Recording and live transcription (ADR 0016-0018).
    # Address phones use to reach the ingest process (wss:// in production).
    ingest_public_url: str = "ws://localhost:8001"
    recorder_ticket_seconds: int = Field(default=60, ge=10, le=600)
    # Ingest keeps incoming frames here until each 30 s chunk is archived.
    ingest_spool_dir: Path = Path(".data/spool")
    # Archived audio (local storage adapter).
    audio_store_dir: Path = Path(".data/audio")
    # "replay": scripted fake (tests, dev); "whisper": local faster-whisper (free, GPU).
    asr_provider: Literal["replay", "whisper"] = "replay"
    asr_replay_script: Path | None = None
    whisper_model: str = "large-v3-turbo"
    whisper_device: Literal["auto", "cuda", "cpu"] = "auto"
    # The post-lecture pass can afford the full model; default to the live one.
    whisper_batch_model: str = "large-v3-turbo"
    # Worker: how often to look for due jobs, and when a running job counts as abandoned.
    jobs_poll_seconds: int = Field(default=10, ge=1, le=300)
    jobs_stale_seconds: int = Field(default=3 * 3600, ge=60)
    jobs_max_attempts: int = Field(default=3, ge=1, le=10)
    # Hold transcription, translation and material jobs while a lecture is live, so a
    # single GPU serves live recognition and translation first.
    jobs_yield_to_live: bool = True
    # Translation (ADR 0024): fake = deterministic, ollama = local LLM (free).
    translator_provider: Literal["fake", "ollama"] = "fake"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    translate_timeout_seconds: float = Field(default=30.0, gt=0, le=600)
    # Study materials (ADR 0026): fake = deterministic, ollama = local LLM (free).
    llm_provider: Literal["fake", "ollama"] = "fake"
    llm_model: str = "qwen2.5:7b"
    llm_timeout_seconds: float = Field(default=300.0, gt=0, le=3600)
    llm_context_tokens: int = Field(default=16384, ge=2048, le=131_072)
    # A live sentence closes at final punctuation, or once it spans this long.
    sentence_max_ms: int = Field(default=8000, ge=1000, le=60_000)
    # A student's language counts as wanted for this long after their stream last
    # refreshed it (the stream refreshes every 15 s).
    live_language_ttl_seconds: int = Field(default=45, ge=15, le=600)
    # Signed audio links for click-to-play in the review screen (ADR 0023).
    audio_link_seconds: int = Field(default=3600, ge=60, le=24 * 3600)
    # Analytics rollups (ADR 0028): days are counted in this time zone.
    analytics_timezone: str = "Europe/Paris"
    live_stream_maxlen: int = Field(default=20_000, ge=1, le=1_000_000)
    live_stream_ttl_seconds: int = Field(default=86_400, ge=60)
    live_publish_timeout_seconds: float = Field(default=0.25, ge=0.01, le=5)

    @property
    def auth_issuer(self) -> str:
        return f"{self.supabase_public_url or self.supabase_url}/auth/v1"

    @property
    def auth_jwks_url(self) -> str:
        return f"{self.auth_issuer}/.well-known/jwks.json"

    @field_validator("database_url")
    @classmethod
    def _require_async_driver(cls, value: str) -> str:
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must use the postgresql+asyncpg:// scheme")
        return value

    @field_validator("redis_url")
    @classmethod
    def _require_redis_scheme(cls, value: str) -> str:
        if not value.startswith(("redis://", "rediss://")):
            raise ValueError("REDIS_URL must use the redis:// or rediss:// scheme")
        return value

    @field_validator("asr_replay_script", mode="before")
    @classmethod
    def _empty_path_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("ingest_public_url")
    @classmethod
    def _require_ws_scheme(cls, value: str) -> str:
        if not value.startswith(("ws://", "wss://")):
            raise ValueError("INGEST_PUBLIC_URL must use the ws:// or wss:// scheme")
        return value.rstrip("/")

    @field_validator("supabase_url", "supabase_public_url", "app_base_url")
    @classmethod
    def _strip_trailing_slash(cls, value: str | None) -> str | None:
        if not value:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("must be an http(s) URL")
        return value.rstrip("/")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
