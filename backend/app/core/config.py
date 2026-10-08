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

    # --- AI agent: LLM ---
    # Provider-agnostic: the agent runtime only talks to app.infra.llm.base.LLMProvider.
    llm_provider: Literal["openai", "anthropic", "mock"] = "openai"
    openai_api_key: str = ""
    openai_model: str = "gpt-5-mini"
    openai_base_url: str | None = None
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    llm_max_output_tokens: int = 1024
    # Reasoning models (gpt-5*, o-series) spend hidden reasoning tokens from the same output budget; without
    # headroom the visible answer comes back empty. Extra budget + effort apply only to those models.
    llm_reasoning_effort: Literal["minimal", "low", "medium", "high"] = "low"
    llm_reasoning_extra_tokens: int = 6000
    # Default timezone for "today"/"yesterday" in AI employee answers (IANA name, e.g. Asia/Kolkata).
    employee_default_timezone: str = "Asia/Kolkata"
    # Number-bound invites (Add number) stay valid longer than self-link codes.
    employee_invite_ttl_hours: int = 24
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 3
    # JSON {"model": {"input": usd_per_1M, "output": usd_per_1M}} merged over built-in estimates.
    llm_pricing_json: str = ""

    # --- AI agent: embeddings / RAG / memory ---
    embedding_provider: Literal["openai", "mock"] = "openai"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536  # must match the vector(1536) columns in the agent migration
    rag_chunk_size: int = 1200
    rag_chunk_overlap: int = 200
    rag_top_k: int = 5
    rag_min_similarity: float = 0.25
    rag_auto_context_min_similarity: float = 0.45
    knowledge_max_upload_bytes: int = 20_000_000
    memory_top_k: int = 5
    memory_min_similarity: float = 0.30

    # --- AI agent: runtime guardrails ---
    agent_max_steps: int = 6
    agent_max_tool_calls: int = 8
    agent_max_calls_per_tool: int = 3
    agent_max_context_tokens: int = 12_000
    agent_max_execution_seconds: float = 90.0
    agent_tool_timeout_seconds: float = 15.0
    agent_max_run_cost_usd: float = 0.50
    agent_org_daily_token_limit: int = 2_000_000
    agent_contact_rate_limit_per_min: int = 10
    agent_approval_ttl_minutes: int = 60
    agent_recent_message_window: int = 20
    agent_summary_trigger_messages: int = 30
    agent_conversation_inactivity_hours: int = 12
    # A human operator replying in a chat (dashboard/API/phone) pauses the agent in that chat this long.
    agent_human_takeover_minutes: int = 30

    # --- AI agent: tools ---
    web_search_provider: Literal["none", "tavily"] = "none"
    tavily_api_key: str = ""
    # Org-defined HTTP tools may never target private/loopback networks unless explicitly allowed (dev only).
    agent_http_tools_allow_private_networks: bool = False

    # --- AI employee: Meta WhatsApp Cloud API channel (the org staff's interface to the platform) ---
    # One official WhatsApp Business number for the whole deployment; staff link their own WhatsApp to their
    # OpenMaytapi account and the agent acts with that user's permissions.
    whatsapp_cloud_access_token: str = ""
    whatsapp_cloud_phone_number_id: str = ""
    whatsapp_cloud_verify_token: str = ""
    whatsapp_cloud_app_secret: str = ""
    whatsapp_cloud_api_version: str = "v25.0"
    whatsapp_cloud_api_base_url: str = "https://graph.facebook.com"
    # Display number in E.164 digits, used to build the wa.me deep link shown when linking an account.
    whatsapp_cloud_display_number: str = ""
    employee_link_code_ttl_minutes: int = 10
    employee_link_attempts_per_hour: int = 5
    employee_unlinked_reply_cooldown_minutes: int = 10
    employee_rate_limit_per_min: int = 20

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
    def _ai_production_guards(self) -> Settings:
        if self.env == "production":
            if self.llm_provider == "mock" or self.embedding_provider == "mock":
                raise ValueError("Mock LLM/embedding providers are not allowed in production")
            if self.agent_http_tools_allow_private_networks:
                raise ValueError("agent_http_tools_allow_private_networks must be false in production")
        return self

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
