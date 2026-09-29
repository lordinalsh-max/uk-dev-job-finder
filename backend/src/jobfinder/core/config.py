"""Application settings, loaded from environment variables and `.env`.

All API keys are optional at this stage: each source/enrichment step checks
for its own key and is skipped when it is missing.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo root `.env` (backend/src/jobfinder/core/config.py -> repo root is parents[4]).
_REPO_ENV = Path(__file__).resolve().parents[4] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_REPO_ENV, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite:///./jobfinder.db"
    log_level: str = "INFO"

    reed_api_key: SecretStr | None = None
    adzuna_app_id: str | None = None
    adzuna_app_key: SecretStr | None = None
    companies_house_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None

    imap_host: str | None = None
    imap_user: str | None = None
    imap_password: SecretStr | None = None
    imap_folder: str = "JobAlerts"

    ingest_interval_hours: int = 6
    enable_llm: bool = False
    enable_scrapers: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
