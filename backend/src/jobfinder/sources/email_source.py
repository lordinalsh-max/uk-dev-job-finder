"""Job source that reads LinkedIn and Indeed alert emails from an IMAP folder.

Read-only by design: the folder is opened with EXAMINE (read-only SELECT) and messages
are fetched with BODY.PEEK, so nothing is marked read, moved or deleted.

Gmail: host imap.gmail.com, an app password (Google Account > Security > 2-Step
Verification > App passwords), and the label name as the folder. Add a filter that
labels mail from LinkedIn and Indeed job alerts.
"""

import asyncio
import imaplib
import logging
from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol

from jobfinder.sources.base import RawJob, SearchQuery, SourceError
from jobfinder.sources.email_alerts import AlertJob, ParsedEmail, parse_email

logger = logging.getLogger(__name__)

MAX_MESSAGES = 200
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def imap_date(day: date) -> str:
    """IMAP's dd-Mon-yyyy, independent of the process locale (unlike strftime %b)."""
    return f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year}"


def quote_folder(folder: str) -> str:
    return '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'


class Mailbox(Protocol):
    async def fetch_since(self, since: date) -> list[bytes]: ...


class ImapMailbox:
    def __init__(
        self,
        host: str,
        port: int,
        user: str,
        password: str,
        folder: str,
        *,
        limit: int = MAX_MESSAGES,
    ) -> None:
        self._host, self._port = host, port
        self._user, self._password = user, password
        self._folder = folder
        self._limit = limit

    async def fetch_since(self, since: date) -> list[bytes]:
        return await asyncio.to_thread(self._fetch_since, since)

    def _fetch_since(self, since: date) -> list[bytes]:
        try:
            with imaplib.IMAP4_SSL(self._host, self._port, timeout=30) as imap:
                imap.login(self._user, self._password)
                status, _ = imap.select(quote_folder(self._folder), readonly=True)
                if status != "OK":
                    raise SourceError(f"IMAP folder {self._folder!r} not found")
                status, data = imap.search(None, "SINCE", imap_date(since))
                if status != "OK" or not data or not data[0]:
                    return []
                ids = data[0].split()[-self._limit :]  # newest last; keep the most recent
                messages = []
                for message_id in ids:
                    status, parts = imap.fetch(message_id.decode(), "(BODY.PEEK[])")
                    for part in parts:
                        if isinstance(part, tuple) and isinstance(part[1], bytes):
                            messages.append(part[1])
                return messages
        except imaplib.IMAP4.error as exc:
            # Server replies ("[AUTHENTICATIONFAILED] Invalid credentials") never echo the
            # password.
            raise SourceError(f"IMAP error: {exc}") from None
        except OSError as exc:
            raise SourceError(
                f"IMAP connection to {self._host} failed: {type(exc).__name__}"
            ) from None


def to_raw_job(job: AlertJob) -> RawJob:
    return RawJob(
        source=job.board,
        source_id=job.job_id,
        url=job.url,
        title=job.title,
        company_name=job.company,
        location_raw=job.location,
        # No description: the alert only has the card. The snippet (often salary or
        # "Remote") lets normalisation pick those up.
        description=job.snippet,
        posted_at=job.received_at,
        payload={
            "board": job.board,
            "title": job.title,
            "company": job.company,
            "location": job.location,
            "snippet": job.snippet,
            "received_at": job.received_at.isoformat(),
        },
    )


def jobs_from_emails(emails: Sequence[ParsedEmail], since: datetime) -> list[RawJob]:
    """Unique jobs from alert emails received since `since`, newest sighting kept."""
    latest: dict[tuple[str, str], AlertJob] = {}
    for parsed in emails:
        if parsed.received_at < since:
            continue
        for job in parsed.jobs:
            key = (job.board, job.job_id)
            if key not in latest or job.received_at > latest[key].received_at:
                latest[key] = job
    return [to_raw_job(job) for job in latest.values()]


class EmailAlertSource:
    """`fetch` ignores the search query: what the alerts contain is decided by the saved
    searches you set up on LinkedIn and Indeed."""

    name = "email"
    uses_query = False

    def __init__(self, mailbox: Mailbox) -> None:
        self._mailbox = mailbox

    async def fetch(
        self, query: SearchQuery, since: datetime, known_ids: frozenset[str] = frozenset()
    ) -> list[RawJob]:
        raw_messages = await self._mailbox.fetch_since(since.date())
        parsed = [parse_email(raw) for raw in raw_messages]
        skipped = sum(1 for p in parsed if p.board is None)
        empty = [p.subject for p in parsed if p.board is not None and not p.jobs]
        if skipped:
            logger.info("email: skipped %d messages not from LinkedIn or Indeed", skipped)
        if empty:
            logger.warning("email: no jobs found in %d alert(s), e.g. %r", len(empty), empty[0])
        return jobs_from_emails(parsed, since)
