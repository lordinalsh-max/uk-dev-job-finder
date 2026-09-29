import httpx
from pydantic import SecretStr

from jobfinder.core.config import Settings
from jobfinder.sources.adzuna import AdzunaSource
from jobfinder.sources.base import JobSource
from jobfinder.sources.reed import ReedSource

SOURCE_NAMES = ("reed", "adzuna")


class SourceNotConfiguredError(Exception):
    pass


def _require(value: SecretStr | str | None, env_var: str) -> str:
    # Empty values count as unset: `.env.example` ships keys as `KEY=`.
    raw = value.get_secret_value() if isinstance(value, SecretStr) else value
    if not raw:
        raise SourceNotConfiguredError(f"{env_var} is not set")
    return raw


def build_source(name: str, settings: Settings, client: httpx.AsyncClient) -> JobSource:
    if name == "reed":
        return ReedSource(_require(settings.reed_api_key, "REED_API_KEY"), client)
    if name == "adzuna":
        return AdzunaSource(
            _require(settings.adzuna_app_id, "ADZUNA_APP_ID"),
            _require(settings.adzuna_app_key, "ADZUNA_APP_KEY"),
            client,
        )
    raise ValueError(f"unknown source {name!r}; expected one of {SOURCE_NAMES}")
