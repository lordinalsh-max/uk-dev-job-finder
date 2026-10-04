"""Application settings, loaded from environment variables and `.env`.

All API keys are optional at this stage: each source/enrichment step checks
for its own key and is skipped when it is missing.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/jobfinder/core/config.py: parents[3] is backend/, parents[4] the repo root.
_BACKEND_DIR = Path(__file__).resolve().parents[3]
_REPO_ENV = _BACKEND_DIR.parent / ".env"
# Anchored to backend/, so the CLI and the server use the same file whatever the cwd.
_DEFAULT_DB = f"sqlite:///{(_BACKEND_DIR / 'jobfinder.db').as_posix()}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_REPO_ENV, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = _DEFAULT_DB
    log_level: str = "INFO"
    # "json" writes one JSON object per line, with context fields kept separate.
    log_format: Literal["text", "json"] = "text"

    # SQLite backups (online, safe while the app runs). The scheduler takes one every
    # BACKUP_INTERVAL_HOURS (0 turns that off) and keeps the newest BACKUP_KEEP.
    backup_dir: Path = _BACKEND_DIR / "backups"
    backup_interval_hours: float = Field(default=24, ge=0)
    backup_keep: int = Field(default=14, ge=1)

    reed_api_key: SecretStr | None = None
    adzuna_app_id: str | None = None
    adzuna_app_key: SecretStr | None = None
    companies_house_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None

    # Job-alert emails (LinkedIn, Indeed). Gmail: imap.gmail.com plus an app password.
    imap_host: str | None = None
    imap_port: int = 993
    imap_user: str | None = None
    imap_password: SecretStr | None = None
    imap_folder: str = "JobAlerts"

    ingest_interval_hours: float = Field(default=6, gt=0)
    enable_scheduler: bool = True
    enable_scrapers: bool = False

    # Optional LLM enrichment (Anthropic API). Off unless enabled and a key is set.
    enable_llm: bool = False
    # Cheapest Claude model ($1 / $5 per million tokens in/out), roughly $0.004 per job.
    llm_model: str = "claude-haiku-4-5"
    llm_monthly_budget_usd: float = Field(default=2.0, ge=0)
    llm_max_calls_per_run: int = Field(default=40, ge=0)

    # Notifications via ntfy (https://ntfy.sh). The topic works like a password.
    ntfy_topic: SecretStr | None = None
    ntfy_server: str = "https://ntfy.sh"
    notify_min_score: float = Field(default=70, ge=0, le=100)
    # Where notification links point. The Vite dev server by default.
    app_url: str = "http://localhost:5173"


@lru_cache
def get_settings() -> Settings:
    return Settings()
