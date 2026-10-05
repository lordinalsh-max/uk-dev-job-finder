"""Application settings, loaded from environment variables and `.env`.

All API keys are optional at this stage: each source/enrichment step checks
for its own key and is skipped when it is missing.
"""

from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from jobfinder.core.schedule import Schedule, parse_times

# backend/src/jobfinder/core/config.py: parents[3] is backend/, parents[4] the repo root.
_BACKEND_DIR = Path(__file__).resolve().parents[3]
_REPO_ENV = _BACKEND_DIR.parent / ".env"
# Anchored to backend/, so the CLI and the server use the same file whatever the cwd.
_DEFAULT_DB = f"sqlite:///{(_BACKEND_DIR / 'jobfinder.db').as_posix()}"
DEFAULT_LOG_FILE = _BACKEND_DIR / "logs" / "jobfinder.log"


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
    # Also log to this file (rotated at 5 MB, 5 kept). `jobfinder serve` defaults it to
    # backend/logs/jobfinder.log, since nobody watches a background process's console.
    log_file: Path | None = None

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

    # Scheduled fetches at these local times (comma-separated HH:MM). Empty: every
    # INGEST_INTERVAL_HOURS instead. Missed slots (PC asleep or off) run on return.
    ingest_times: str = "07:30,18:00"
    timezone: str = "Europe/London"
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
    # Where notification links point. The Vite dev server by default; `jobfinder serve`
    # users want http://localhost:8080.
    app_url: str = "http://localhost:5173"
    # The built frontend that `jobfinder serve` serves (`pnpm build` writes it).
    frontend_dist: Path = _BACKEND_DIR.parent / "frontend" / "dist"

    @field_validator("ingest_times")
    @classmethod
    def _check_times(cls, value: str) -> str:
        parse_times(value)
        return value

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"unknown timezone {value!r}, e.g. Europe/London") from None
        return value

    def schedule(self) -> Schedule:
        return Schedule(
            times=parse_times(self.ingest_times),
            tz=ZoneInfo(self.timezone),
            interval=timedelta(hours=self.ingest_interval_hours),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
