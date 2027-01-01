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

    # --- corpus / ingestion -------------------------------------------------
    SNAPSHOT_PATH: str = "../arancel-mx/data"
    EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_BATCH_SIZE: int = Field(default=100, gt=0, le=2048)
    EMBEDDING_DIMENSIONS: int = Field(default=1536, gt=0)
    INGEST_MAX_FILE_MB: int = Field(default=200, gt=0)
    INGEST_ALLOWED_EXTENSIONS: str = ".duckdb,.csv,.pdf,.html,.htm,.docx,.json,.txt"
    AUTO_INGEST_ON_START: bool = False

    # --- retrieval ----------------------------------------------------------
    RETRIEVAL_TOP_K: int = Field(default=8, gt=0, le=100)
    RRF_K: int = Field(default=60, gt=0)
    RERANK_ENABLED: bool = True
    RERANK_MODEL: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
    HNSW_EF_SEARCH: int = Field(default=40, gt=0)

    # --- classification -----------------------------------------------------
    LLM_FAKE: bool = False
    LLM_PRIMARY_MODEL: str = "deepseek/deepseek-flash"
    LLM_FALLBACK_MODEL: str = "gpt-6-luna"
    LLM_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0)
    LLM_MAX_OUTPUT_TOKENS: int = Field(default=3000, gt=0)
    ABSTENTION_THRESHOLD: float = Field(default=0.70, ge=0, le=1)
    SCOPE_GATE_ENABLED: bool = True
    SCOPE_GATE_CLASSIFIER_ENABLED: bool = True
    SCOPE_GATE_MAX_TOKENS: int = Field(default=256, gt=0)
    SCOPE_GATE_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0)
    MIN_QUERY_CHARS: int = 10
    MAX_QUERY_CHARS: int = 2000
    IDEMPOTENCY_CACHE_SIZE: int = Field(default=256, gt=0)
    PROMPT_VERSION: str = "classify-v1"

    # --- agent (spec 023): bounded, feature-flagged, off by default --------
    AGENT_ENABLED: bool = False
    AGENT_MAX_STEPS: int = Field(default=6, ge=1, le=8)
    AGENT_MAX_TOOL_CALLS: int = Field(default=6, ge=1, le=12)
    AGENT_TIMEOUT_SECONDS: float = Field(default=60.0, ge=1.0, le=60.0)
    AGENT_MAX_COST_USD: float = Field(default=0.06, ge=0.001, le=0.10)
    AGENT_TOOL_TOP_K: int = Field(default=8, ge=1, le=10)
    AGENT_TOOL_RESULT_MAX_CHARS: int = Field(default=6000, ge=200, le=8000)
    AGENT_MAX_ARGUMENT_CHARS: int = Field(default=300, ge=20, le=500)
    AGENT_STEP_MAX_TOKENS: int = Field(default=3000, ge=100, le=4000)

    # --- agent trace log files ----------------------------------------------
    # One <level>-<timestamp>.txt report per classification call (spec 015).
    AGENT_TRACE_LOG_ENABLED: bool = True
    AGENT_TRACE_LOG_DIR: str = "evals/logs_agent_trace"

    # --- cache --------------------------------------------------------------
    CACHE_ENABLED: bool = True
    CACHE_LOG_ONLY: bool = False
    SEMANTIC_CACHE_THRESHOLD: float = Field(default=0.92, ge=0, le=1)
    CACHE_TTL_SECONDS: int = Field(default=86400, gt=0)

    # --- Logfire export (spec 017) ------------------------------------------
    LOGFIRE_ENABLED: bool = True
    LOGFIRE_TOKEN: str | None = None
    LOGFIRE_SERVICE_NAME: str = "paca"

    # --- prices (USD per 1M tokens) ----------------------------------------
    PRICE_DEEPSEEK_FLASH_IN: float = 0.15
    PRICE_DEEPSEEK_FLASH_OUT: float = 0.60
    PRICE_GPT_6_LUNA_IN: float = 0.10
    PRICE_GPT_6_LUNA_OUT: float = 0.50
    PRICE_GPT_6_LUNA_CACHED_IN: float = 0.01
    PRICE_EMBEDDING_PER_M: float = 0.02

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

    @property
    def agent_trace_log_dir(self) -> Path:
        """Trace log directory; a relative path resolves against the repository root."""
        directory = Path(self.AGENT_TRACE_LOG_DIR)
        return directory if directory.is_absolute() else REPO_ROOT / directory

    @property
    def allowed_extensions(self) -> set[str]:
        """Lower-cased allowed upload extensions."""
        return {
            ext.strip().lower()
            for ext in self.INGEST_ALLOWED_EXTENSIONS.split(",")
            if ext.strip()
        }


@lru_cache
def get_settings() -> Settings:
    """Lazy, side-effect-free settings factory. Cleared in tests via cache_clear."""
    return Settings()
