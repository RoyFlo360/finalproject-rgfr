"""Typed application settings, loaded from the environment and the repo-root .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve .env from the repository root so settings load the same way regardless
# of the working directory the server is started from.
REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = REPO_ROOT / ".env"


class Settings(BaseSettings):
    """Application settings.

    Defaults run on a laptop with no external service: SQLite file and no keys.
    Compose overrides ``DATABASE_URL`` and ``REDIS_URL`` with service names.
    """

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: Literal["development", "staging", "production"] = "development"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    APP_VERSION: str = "0.1.0"

    DATABASE_URL: str = "sqlite:///var/customs_rag.db"
    REDIS_URL: str = "redis://localhost:6379"
    PROBE_TIMEOUT_SECONDS: float = Field(default=2.0, gt=0, le=30)

    # Explicit origin allow-list, comma-separated. Never a wildcard.
    CORS_ALLOWED_ORIGINS: str = "http://localhost:8501"

    OPENAI_API_KEY: str | None = None
    DEEPSEEK_API_KEY: str | None = None

    @field_validator("CORS_ALLOWED_ORIGINS")
    @classmethod
    def _reject_wildcard(cls, value: str) -> str:
        origins = [origin.strip() for origin in value.split(",") if origin.strip()]
        if "*" in origins:
            raise ValueError("CORS_ALLOWED_ORIGINS must be an explicit allow-list, not '*'")
        return value

    @property
    def cors_origins(self) -> list[str]:
        """The allow-list as a list of origins."""
        return [origin.strip() for origin in self.CORS_ALLOWED_ORIGINS.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Lazy, side-effect-free settings factory. Cleared in tests via cache_clear."""
    return Settings()
