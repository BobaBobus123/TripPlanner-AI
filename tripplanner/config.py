from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import (
    AliasChoices,
    AnyHttpUrl,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    demo_token: SecretStr | None = None
    cors_allowed_origins: str = ""
    provider: Literal["auto", "mock", "openai_compat", "ollama"] = Field(
        default="auto",
        validation_alias=AliasChoices("LLM_PROVIDER", "PROVIDER"),
    )
    app_admin_email: str | None = None
    email_backend: Literal["development", "smtp"] = "development"
    email_from: str | None = None
    public_base_url: AnyHttpUrl = "http://127.0.0.1:8000"
    nominatim_base_url: AnyHttpUrl = "https://nominatim.openstreetmap.org"
    email_verification_ttl_minutes: int = Field(default=30, ge=5, le=1440)
    password_reset_ttl_minutes: int = Field(default=15, ge=5, le=60)
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    recorded_mode: Literal["disabled", "replay", "record", "passthrough"] = "disabled"
    recorded_path: str = "recordings/plans.jsonl"
    storage_backend: Literal["memory", "sqlite", "postgres"] = "sqlite"
    sqlite_path: Path = Path("data/tripplanner.sqlite3")
    app_log_path: Path = Path("logs/app.jsonl")
    app_log_max_bytes: int = Field(default=5_000_000, ge=1024, le=100_000_000)
    app_log_backup_count: int = Field(default=3, ge=1, le=20)
    database_url: SecretStr | None = None
    session_cookie_secure: bool | None = None
    session_ttl_hours: int = Field(default=336, ge=1, le=2160)
    worker_poll_seconds: float = Field(default=1, gt=0, le=30)
    worker_lease_seconds: int = Field(default=90, ge=15, le=600)
    run_worker_in_web: bool = False
    ai_enabled: bool = True
    ai_jobs_per_user_per_day: int = Field(default=10, ge=1, le=1000)
    max_concurrent_ai_requests: int = Field(default=2, ge=1, le=32)
    openai_compat_base_url: AnyHttpUrl = Field(
        default="https://integrate.api.nvidia.com/v1",
        validation_alias=AliasChoices(
            "LLM_BASE_URL", "OPENAI_COMPAT_BASE_URL"
        ),
    )
    openai_compat_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "LLM_API_KEY", "OPENAI_COMPAT_API_KEY"
        ),
    )
    openai_compat_model: str = Field(
        default="nvidia/nemotron-3.5-bolt-e4b",
        validation_alias=AliasChoices("LLM_MODEL", "OPENAI_COMPAT_MODEL"),
    )
    openai_compat_free_tier: bool = False
    ollama_base_url: AnyHttpUrl = "http://127.0.0.1:11434/v1"
    ollama_model: str = "qwen2.5:3b"
    ollama_timeout_seconds: float = Field(default=300, gt=0, le=600)
    ollama_overall_deadline_seconds: float = Field(default=330, gt=0, le=600)
    google_maps_api_key: SecretStr | None = None
    provider_timeout_seconds: float = Field(
        default=30,
        gt=0,
        le=180,
        validation_alias=AliasChoices(
            "LLM_TIMEOUT_SECONDS", "PROVIDER_TIMEOUT_SECONDS"
        ),
    )
    overall_deadline_seconds: float = Field(
        default=45,
        gt=0,
        le=240,
        validation_alias=AliasChoices(
            "LLM_OVERALL_DEADLINE_SECONDS", "OVERALL_DEADLINE_SECONDS"
        ),
    )
    provider_max_retries: int = Field(default=1, ge=0, le=3)
    provider_retry_base_delay_seconds: float = Field(default=0.25, ge=0, le=5)
    provider_retry_max_delay_seconds: float = Field(default=2, ge=0, le=10)
    circuit_breaker_failure_threshold: int = Field(default=3, ge=1, le=20)
    circuit_breaker_recovery_seconds: float = Field(default=30, gt=0, le=600)
    plan_cache_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    max_context_tokens: int = Field(
        default=3000,
        ge=128,
        le=16000,
        validation_alias=AliasChoices(
            "LLM_MAX_CONTEXT_TOKENS", "MAX_CONTEXT_TOKENS"
        ),
    )
    max_output_tokens: int = Field(
        default=2000,
        ge=128,
        le=8000,
        validation_alias=AliasChoices(
            "LLM_MAX_OUTPUT_TOKENS", "MAX_OUTPUT_TOKENS"
        ),
    )
    daily_budget_usd: Decimal = Field(default=Decimal("5.00"), gt=0, max_digits=10, decimal_places=4)
    input_cost_per_million_tokens: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=10, decimal_places=4
    )
    output_cost_per_million_tokens: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=10, decimal_places=4
    )
    mock_failure_mode: Literal[
        "none",
        "delay",
        "timeout",
        "rate_limit",
        "unavailable",
        "invalid_json",
        "stream_interrupted",
    ] = "none"
    mock_delay_seconds: float = Field(default=0.05, ge=0, le=5)

    @field_validator("app_admin_email")
    @classmethod
    def normalize_admin_email(cls, value: str | None) -> str | None:
        normalized = value.strip().lower() if value else ""
        return normalized or None

    @field_validator("email_from")
    @classmethod
    def validate_email_from(cls, value: str | None) -> str | None:
        if value is not None and (
            not value.strip() or "\r" in value or "\n" in value
        ):
            raise ValueError("EMAIL_FROM must be a non-empty single-line address")
        return value.strip() if value else None

    @field_validator("cors_allowed_origins")
    @classmethod
    def validate_cors_origins(cls, value: str) -> str:
        origins = [origin.strip() for origin in value.split(",") if origin.strip()]
        for origin in origins:
            try:
                parsed = urlsplit(origin)
                _ = parsed.port
            except ValueError as exc:
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS must contain explicit HTTP(S) origins"
                ) from exc
            if (
                "*" in origin
                or parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS must contain explicit HTTP(S) origins"
                )
        return ",".join(dict.fromkeys(origins))

    @property
    def cors_origins(self) -> list[str]:
        return [
            origin
            for origin in self.cors_allowed_origins.split(",")
            if origin
        ]

    @property
    def openai_compat_available(self) -> bool:
        has_key = bool(
            self.openai_compat_api_key
            and self.openai_compat_api_key.get_secret_value().strip()
        )
        has_prices = (
            self.input_cost_per_million_tokens
            + self.output_cost_per_million_tokens
            > 0
        )
        return self.recorded_mode == "replay" or (
            has_key and (has_prices or self.openai_compat_free_tier)
        )

    @property
    def default_provider_mode(self) -> Literal["mock", "openai_compat", "ollama"]:
        if self.provider != "auto":
            return self.provider
        return "openai_compat" if self.openai_compat_available else "mock"

    @property
    def ollama_available(self) -> bool:
        return bool(self.ollama_model.strip())

    @model_validator(mode="after")
    def validate_provider_configuration(self) -> "Settings":
        if (
            self.app_env == "production"
            and self.email_backend == "smtp"
            and not self.smtp_starttls
        ):
            raise ValueError("SMTP_STARTTLS must be enabled in production")
        if self.email_backend == "smtp":
            if not self.smtp_host or not self.email_from:
                raise ValueError("SMTP_HOST and EMAIL_FROM are required for SMTP email")
            if bool(self.smtp_username) != bool(self.smtp_password):
                raise ValueError("SMTP_USERNAME and SMTP_PASSWORD must be configured together")
        if self.app_env == "production" and self.storage_backend != "postgres":
            raise ValueError("STORAGE_BACKEND=postgres is required in production")
        if (
            self.app_env == "production"
            and urlsplit(str(self.public_base_url)).scheme != "https"
        ):
            raise ValueError("PUBLIC_BASE_URL must use HTTPS in production")
        if self.app_env == "production" and self.session_cookie_secure is False:
            raise ValueError("SESSION_COOKIE_SECURE cannot be disabled in production")
        if self.app_env == "production" and (
            self.demo_token is None
            or len(self.demo_token.get_secret_value()) < 32
        ):
            raise ValueError("DEMO_TOKEN with at least 32 characters is required in production")
        if self.storage_backend == "postgres" and self.database_url is None:
            raise ValueError("DATABASE_URL is required when STORAGE_BACKEND=postgres")
        if self.provider == "openai_compat" and self.recorded_mode != "replay":
            if self.openai_compat_api_key is None or not self.openai_compat_api_key.get_secret_value().strip():
                raise ValueError(
                    "OPENAI_COMPAT_API_KEY is required for the openai_compat "
                    "provider (or set LLM_API_KEY)"
                )
            if not self.openai_compat_model.strip():
                raise ValueError("OPENAI_COMPAT_MODEL must not be blank")
            if (
                not self.openai_compat_free_tier
                and self.input_cost_per_million_tokens
                + self.output_cost_per_million_tokens
                <= 0
            ):
                raise ValueError(
                    "Configure token prices or set OPENAI_COMPAT_FREE_TIER=true for a free-tier account"
                )
        if self.provider == "ollama" and not self.ollama_available:
            raise ValueError("OLLAMA_MODEL must not be blank for the ollama provider")
        return self
