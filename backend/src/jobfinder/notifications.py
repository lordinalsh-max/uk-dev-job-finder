"""Push notifications for new strong matches and failing sources, via ntfy.

ntfy (https://docs.ntfy.sh/publish/) takes a JSON POST to the server root. On the public
ntfy.sh server anyone who knows the topic can read it, so the topic works like a password.
Job titles and companies are sent to that server.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

import httpx
from sqlmodel import Session, col, select

from jobfinder.core.config import Settings
from jobfinder.models import Job, JobStatus

logger = logging.getLogger(__name__)

DIGEST_LIMIT = 10


@dataclass(frozen=True)
class Notification:
    title: str
    message: str
    click: str | None = None
    tags: list[str] = field(default_factory=list)
    priority: int = 3  # ntfy: 1 (min) to 5 (max)


class Notifier(Protocol):
    async def send(self, notification: Notification) -> None: ...


class NtfyNotifier:
    def __init__(self, client: httpx.AsyncClient, server: str, topic: str) -> None:
        self._client = client
        self._server = server.rstrip("/")
        self._topic = topic

    async def send(self, notification: Notification) -> None:
        body: dict[str, object] = {
            "topic": self._topic,
            "title": notification.title,
            "message": notification.message,
            "tags": notification.tags,
            "priority": notification.priority,
        }
        if notification.click:
            body["click"] = notification.click
        # The topic travels in the body, not the URL, so errors can't leak it into logs.
        response = await self._client.post(f"{self._server}/", json=body)
        response.raise_for_status()


def build_notifier(settings: Settings, client: httpx.AsyncClient) -> Notifier | None:
    if settings.ntfy_topic is None or not settings.ntfy_topic.get_secret_value():
        return None
    return NtfyNotifier(client, settings.ntfy_server, settings.ntfy_topic.get_secret_value())


def pending_matches(session: Session, min_score: float) -> list[Job]:
    """Strong new matches not notified yet, best first."""
    return list(
        session.exec(
            select(Job)
            .where(
                col(Job.notified_at).is_(None),
                col(Job.filtered_out).is_(False),
                col(Job.status) == JobStatus.new,
                col(Job.score) >= min_score,
            )
            .order_by(col(Job.score).desc())
        ).all()
    )


def _salary(job: Job) -> str | None:
    best = job.salary_annual_max or job.salary_annual_min
    return f"£{best / 1000:.0f}k" if best else None


def digest(jobs: list[Job], app_url: str) -> Notification:
    lines = []
    for job in jobs[:DIGEST_LIMIT]:
        details = [job.location_normalised or job.location_raw, str(job.remote_policy)]
        salary = _salary(job)
        if salary:
            details.append(salary)
        where = ", ".join(d for d in details if d and d != "unknown")
        lines.append(f"{job.score or 0:.0f} · {job.title} - {job.company_name} ({where})")
    if len(jobs) > DIGEST_LIMIT:
        lines.append(f"…and {len(jobs) - DIGEST_LIMIT} more")
    top = max((job.score or 0) for job in jobs)
    return Notification(
        title=f"{len(jobs)} new job match{'es' if len(jobs) != 1 else ''}",
        message="\n".join(lines),
        click=app_url,
        tags=["briefcase"],
        priority=4 if top >= 85 else 3,
    )


async def notify_new_matches(
    session: Session, notifier: Notifier, min_score: float, app_url: str, now: datetime
) -> int:
    """Send one digest of pending matches and mark them notified. On failure nothing is
    marked, so they're retried after the next run."""
    jobs = pending_matches(session, min_score)
    if not jobs:
        return 0
    await notifier.send(digest(jobs, app_url))
    for job in jobs:
        job.notified_at = now
        session.add(job)
    session.commit()
    return len(jobs)


def source_stale_alert(source: str, last_success: datetime, app_url: str) -> Notification:
    return Notification(
        title=f"No new data from {source}",
        message=(
            f"{source} last fetched successfully on {last_success:%d %b %H:%M} UTC. "
            "Check the Status page."
        ),
        click=f"{app_url.rstrip('/')}/status",
        tags=["hourglass"],
        priority=4,
    )


def source_failing_alert(
    source: str, failures: int, error: str | None, app_url: str
) -> Notification:
    return Notification(
        title=f"{source} has failed {failures} times in a row",
        message=f"Last error: {error or 'unknown'}. Scheduled fetches are backing off.",
        click=app_url,
        tags=["warning"],
        priority=4,
    )
