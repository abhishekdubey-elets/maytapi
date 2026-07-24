"""Application configuration.

All settings are sourced from environment variables prefixed ``OPENMAYTAPI_`` (see ``.env.example``).
Settings are validated once at import via :func:`get_settings`, which is cached so the object is a
process-wide singleton and safe to import anywhere.
"""

from __future__ import annotations

import base64
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, PostgresDsn, RedisDsn, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["development", "staging", "production", "test"]


class Settings(BaseSettings):
    """Strongly-typed application settings."""

    model_config = SettingsConfigDict(
        env_prefix="OPENMAYTAPI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Core ---
    env: Environment = "development"
    debug: bool = False
    log_level: str = "INFO"
    api_base_url: str = "http://localhost:8000"
    dashboard_url: str = "http://localhost:3000"
    api_v1_prefix: str = "/api/v1"
    project_name: str = "OpenMaytapi"

    # --- Security ---
    secret_key: str = Field(min_length=16)
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 2_592_000
    encryption_key: str = Field(description="urlsafe-base64 32-byte key for envelope encryption")
    api_key_prefix: str = "om_live"
    password_reset_ttl_seconds: int = 3600
    email_verify_ttl_seconds: int = 86_400
    invitation_ttl_seconds: int = 604_800

    # --- Database ---
    database_url: PostgresDsn | None = None
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "openmaytapi"
    postgres_password: str = "openmaytapi"
    postgres_db: str = "openmaytapi"
    db_pool_size: int = 20
    db_max_overflow: int = 10
    db_echo: bool = False

    # --- Redis / broker ---
    redis_url: RedisDsn = "redis://localhost:6379/0"  # type: ignore[assignment]
    broker_url: str = "redis://localhost:6379/1"
    result_backend: str = "redis://localhost:6379/2"
    broker_kind: Literal["redis_streams", "rabbitmq"] = "redis_streams"
    rabbitmq_url: str | None = None

    # --- Bridge ---
    bridge_url: str = "http://localhost:9100"
    bridge_internal_token: str = "dev-bridge-shared-secret-change-me"
    bridge_liveness_seconds: int = 90

    # --- Storage ---
    storage_backend: Literal["s3", "local"] = "s3"
    s3_endpoint_url: str | None = None
    s3_region: str = "us-east-1"
    s3_bucket: str = "openmaytapi-media"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_force_path_style: bool = True
    local_storage_dir: str = "/tmp/openmaytapi-media"
    signed_url_ttl_seconds: int = 3600

    # --- Email ---
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "OpenMaytapi <no-reply@openmaytapi.local>"
    smtp_tls: bool = False

    # --- OAuth ---
    google_client_id: str = ""
    google_client_secret: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""

    # --- Billing ---
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_publishable_key: str = ""

    # --- Observability ---
    sentry_dsn: str = ""
    otel_exporter_otlp_endpoint: str = ""
    prometheus_enabled: bool = True

    # --- Networking ---
    # NoDecode: values come from env as comma-separated strings, parsed by _split_csv below — without it
    # pydantic-settings would try to JSON-decode them and reject a bare "http://localhost:3000".
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:3000"])
    trusted_hosts: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["*"])
    default_rate_limit_per_min: int = 120

    # --- Bulk sending guardrails ---
    # Ceiling on outbound messages per device per UTC day. WhatsApp bans are driven far more by
    # recipient reports and "obvious automation" volume than by raw throughput, so this is a
    # deliberate brake: a bulk job that hits the cap defers to the next day instead of pushing on.
    bulk_daily_cap_per_device: int = 250

    # ------------------------------------------------------------------ validators
    @field_validator("cors_origins", "trusted_hosts", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        """Accept a comma-separated string from env for list fields."""
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @field_validator("encryption_key")
    @classmethod
    def _validate_encryption_key(cls, v: str) -> str:
        try:
            raw = base64.urlsafe_b64decode(_pad_b64(v))
        except Exception as exc:
            raise ValueError("encryption_key must be urlsafe base64") from exc
        if len(raw) != 32:
            raise ValueError("encryption_key must decode to exactly 32 bytes")
        return v

    @model_validator(mode="after")
    def _assemble_database_url(self) -> Settings:
        if self.database_url is None:
            self.database_url = PostgresDsn(
                f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
                f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
            )
        return self

    # ------------------------------------------------------------------ helpers
    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def sqlalchemy_url(self) -> str:
        return str(self.database_url)

    @property
    def sync_sqlalchemy_url(self) -> str:
        """Sync driver URL for Alembic."""
        return str(self.database_url).replace("+asyncpg", "+psycopg2")

    @property
    def encryption_key_bytes(self) -> bytes:
        return base64.urlsafe_b64decode(_pad_b64(self.encryption_key))


def _pad_b64(v: str) -> str:
    return v + "=" * (-len(v) % 4)


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings singleton."""
    return Settings()  # type: ignore[call-arg]


settings = get_settings()
