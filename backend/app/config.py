from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_env: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "FeedWatch"
    app_base_url: str = "http://localhost:8000"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"

    # Database
    database_url: str = (
        "postgresql+asyncpg://feedwatch:feedwatch_dev_password@localhost:5432/feedwatch"
    )
    database_sync_url: str = (
        "postgresql+psycopg://feedwatch:feedwatch_dev_password@localhost:5432/feedwatch"
    )
    db_pool_size: int = 15
    db_max_overflow: int = 20

    # Security
    secret_key: str = Field(
        default="dev_only_insecure_secret_key_change_before_production_32chars",
        min_length=32,
    )
    access_token_expire_minutes: int = 480
    admin_username: str = "admin"
    admin_email: str = "admin@feedwatch.local"
    admin_initial_password: str = "FeedWatchAdmin123!"
    cors_origins: str = "http://localhost:5173,http://localhost:3000,http://localhost:8080"

    # Network & SSRF safety
    allow_local_fixture_hosts: bool = False
    allowed_fixture_hosts: str = "127.0.0.1,localhost"
    default_user_agent: str = "FeedWatchBot/1.0 (+https://github.com/gmaanx/feedwatch)"
    http_timeout_seconds: float = 20.0
    http_max_connections: int = 40
    http_max_keepalive: int = 20
    default_requests_per_second: float = 2.0

    # Playwright
    playwright_headless: bool = True
    playwright_max_concurrent_contexts: int = 3
    playwright_default_timeout_ms: int = 25000

    # Scheduler
    enable_embedded_scheduler: bool = False
    scheduler_poll_interval_seconds: int = 5
    scheduler_heartbeat_interval_seconds: int = 10
    scheduler_max_concurrent_jobs: int = 4
    scheduler_default_job_timeout_seconds: int = 300
    scheduler_stale_run_timeout_seconds: int = 600

    # Rate limits
    auth_rate_limit_per_minute: int = 10
    sensitive_api_rate_limit_per_minute: int = 30

    # Alerting
    alert_webhook_url: str = ""
    alert_webhook_secret: str = ""
    alert_min_severity: Literal["info", "warning", "error", "critical"] = "error"

    # Retention defaults
    retention_max_run_days: int = 90
    retention_max_error_days: int = 90
    retention_max_quarantine_days: int = 30
    retention_max_versions_per_record: int = 50

    @field_validator("app_base_url")
    @classmethod
    def strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def allowed_fixture_host_set(self) -> set[str]:
        return {h.strip().lower() for h in self.allowed_fixture_hosts.split(",") if h.strip()}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
