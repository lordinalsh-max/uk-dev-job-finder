import httpx
from pydantic import SecretStr

from jobfinder.core.config import Settings
from jobfinder.sources.adzuna import AdzunaSource
from jobfinder.sources.base import JobSource
from jobfinder.sources.email_source import EmailAlertSource, ImapMailbox
from jobfinder.sources.reed import ReedSource

SOURCE_NAMES = ("reed", "adzuna", "email")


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
    if name == "email":
        return EmailAlertSource(build_mailbox(settings))
    raise ValueError(f"unknown source {name!r}; expected one of {SOURCE_NAMES}")


def build_mailbox(settings: Settings) -> ImapMailbox:
    return ImapMailbox(
        _require(settings.imap_host, "IMAP_HOST"),
        settings.imap_port,
        _require(settings.imap_user, "IMAP_USER"),
        _require(settings.imap_password, "IMAP_PASSWORD"),
        settings.imap_folder,
    )


async def configuration_problems(settings: Settings) -> dict[str, str | None]:
    """For each source, why it can't run (a missing setting), or None if it's configured.
    Nothing is called: building a source only reads settings."""
    problems: dict[str, str | None] = {}
    async with httpx.AsyncClient() as client:
        for name in SOURCE_NAMES:
            try:
                build_source(name, settings, client)
            except SourceNotConfiguredError as exc:
                problems[name] = str(exc)
            else:
                problems[name] = None
    return problems
