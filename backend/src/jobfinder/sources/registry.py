import httpx
from pydantic import SecretStr

from jobfinder.core.config import Settings
from jobfinder.sources.base import JobSource
from jobfinder.sources.reed import ReedSource

SOURCE_NAMES = ("reed",)


class SourceNotConfiguredError(Exception):
    pass


def _require(value: SecretStr | None, env_var: str) -> str:
    # Empty values count as unset: `.env.example` ships keys as `KEY=`.
    if value is None or not value.get_secret_value():
        raise SourceNotConfiguredError(f"{env_var} is not set")
    return value.get_secret_value()


def build_source(name: str, settings: Settings, client: httpx.AsyncClient) -> JobSource:
    if name == "reed":
        return ReedSource(_require(settings.reed_api_key, "REED_API_KEY"), client)
    raise ValueError(f"unknown source {name!r}; expected one of {SOURCE_NAMES}")
