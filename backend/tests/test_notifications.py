import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr
from sqlmodel import Session

from jobfinder.core.config import Settings
from jobfinder.models import Job, JobStatus, RemotePolicy
from jobfinder.notifications import (
    DIGEST_LIMIT,
    Notification,
    NtfyNotifier,
    build_notifier,
    digest,
    notify_new_matches,
    pending_matches,
)

NOW = datetime(2026, 9, 29, 12, 0, tzinfo=UTC)


def _job(n: int, **fields: Any) -> Job:
    base: dict[str, Any] = {
        "source": "reed",
        "source_id": str(n),
        "url": f"https://reed.example/{n}",
        "title": f"Python Developer {n}",
        "company_name": "Acme",
        "location_normalised": "London",
        "remote_policy": RemotePolicy.hybrid,
        "salary_annual_max": 80_000,
        "score": 80.0,
        "first_seen_at": NOW,
        "last_seen_at": NOW,
    }
    return Job(**(base | fields))


def test_pending_matches_selects_unnotified_strong_new_passing_jobs(session: Session) -> None:
    session.add_all(
        [
            _job(1, score=90),
            _job(2, score=75),
            _job(3, score=60),  # below threshold
            _job(4, filtered_out=True),
            _job(5, status=JobStatus.dismissed),
            _job(6, notified_at=NOW),
            _job(7, score=None),
        ]
    )
    session.commit()

    assert [job.source_id for job in pending_matches(session, 70)] == ["1", "2"]


def test_digest_formats_and_truncates() -> None:
    jobs = [_job(n, score=90 - n) for n in range(DIGEST_LIMIT + 2)]

    notification = digest(jobs, "http://localhost:5173")

    lines = notification.message.splitlines()
    assert notification.title == f"{DIGEST_LIMIT + 2} new job matches"
    assert lines[0] == "90 · Python Developer 0 - Acme (London, hybrid, £80k)"
    assert lines[-1] == "…and 2 more"
    assert notification.priority == 4  # top score >= 85
    assert notification.click == "http://localhost:5173"


def test_digest_skips_unknown_details() -> None:
    job = _job(
        1,
        location_normalised=None,
        remote_policy=RemotePolicy.unknown,
        salary_annual_max=None,
        score=72,
    )
    notification = digest([job], "http://app")
    assert notification.message == "72 · Python Developer 1 - Acme ()"
    assert notification.title == "1 new job match"
    assert notification.priority == 3


class FailingNotifier:
    async def send(self, notification: Notification) -> None:
        raise httpx.ConnectError("ntfy down")


@pytest.mark.anyio
async def test_failed_send_leaves_jobs_pending(session: Session) -> None:
    session.add(_job(1))
    session.commit()

    with pytest.raises(httpx.ConnectError):
        await notify_new_matches(session, FailingNotifier(), 70, "http://app", NOW)

    assert len(pending_matches(session, 70)) == 1


@pytest.mark.anyio
@respx.mock
async def test_ntfy_notifier_posts_json_with_topic_in_body() -> None:
    route = respx.post("https://ntfy.example/").respond(200, json={"id": "abc"})

    async with httpx.AsyncClient() as client:
        await NtfyNotifier(client, "https://ntfy.example/", "secret-topic-123").send(
            Notification(title="T", message="M", click="http://app", tags=["briefcase"])
        )

    body = json.loads(route.calls[0].request.content)
    assert body == {
        "topic": "secret-topic-123",
        "title": "T",
        "message": "M",
        "tags": ["briefcase"],
        "priority": 3,
        "click": "http://app",
    }
    assert "secret-topic-123" not in str(route.calls[0].request.url)


@pytest.mark.anyio
async def test_build_notifier_needs_a_topic() -> None:
    async with httpx.AsyncClient() as client:
        assert build_notifier(Settings(ntfy_topic=None), client) is None
        assert build_notifier(Settings(ntfy_topic=SecretStr("")), client) is None
        assert isinstance(build_notifier(Settings(ntfy_topic=SecretStr("t")), client), NtfyNotifier)
