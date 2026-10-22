from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DASH_", env_file=".env", extra="ignore")

    app_name: str = "Dashboard API"
    debug: bool = True
    api_prefix: str = "/api/v1"

    # Storage
    database_url: str = "sqlite:///./data/dashboard.db"
    storage_root: Path = Path("./data/storage")

    # Limits
    max_upload_bytes: int = 50 * 1024 * 1024
    max_query_rows: int = 5_000
    max_query_groups: int = 1_000
    query_timeout_seconds: int = 30

    # Sessions
    session_cookie_name: str = "dashboard_session"
    session_ttl_days: int = 14
    session_secret: str = "dev-secret-change-me"

    # CORS
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def storage_path(self) -> Path:
        return self.storage_root.resolve()


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.storage_root.mkdir(parents=True, exist_ok=True)
    return settings
