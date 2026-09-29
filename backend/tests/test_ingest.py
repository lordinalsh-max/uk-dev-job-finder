from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session, select

from jobfinder.models import IngestRun, IngestStatus, Job, JobStatus
from jobfinder.pipeline.ingest import run_ingest
from jobfinder.sources.base import RawJob, SearchQuery

pytestmark = pytest.mark.anyio

QUERY = SearchQuery(keywords="developer")
T0 = datetime(2026, 9, 29, 9, 0, tzinfo=UTC)


def _raw(source_id: str, title: str = "Python Developer") -> RawJob:
    return RawJob(
        source="fake",
        source_id=source_id,
        url=f"https://example.com/jobs/{source_id}",
        title=title,
        company_name="Example Ltd",
        posted_at=T0 - timedelta(days=1),
        payload={"id": source_id},
    )


class FakeSource:
    name = "fake"

    def __init__(self, jobs: list[RawJob] | Exception) -> None:
        self.jobs = jobs

    async def fetch(self, query: SearchQuery, since: datetime) -> list[RawJob]:
        if isinstance(self.jobs, Exception):
            raise self.jobs
        return self.jobs


def _clock(start: datetime) -> Iterator[datetime]:
    current = start
    while True:
        yield current
        current += timedelta(seconds=1)


async def _ingest(session: Session, source: FakeSource, start: datetime = T0) -> IngestRun:
    ticks = _clock(start)
    return await run_ingest(
        session, source, QUERY, start - timedelta(days=7), trigger="test", now=lambda: next(ticks)
    )


async def test_inserts_new_jobs_and_records_run(session: Session) -> None:
    run = await _ingest(session, FakeSource([_raw("1"), _raw("2")]))

    assert run.status is IngestStatus.succeeded
    assert (run.fetched, run.new, run.updated, run.errors) == (2, 2, 0, 0)
    assert run.finished_at is not None
    assert run.finished_at > run.started_at

    jobs = session.exec(select(Job).order_by(Job.source_id)).all()
    assert [job.source_id for job in jobs] == ["1", "2"]
    assert jobs[0].status is JobStatus.new
    assert jobs[0].first_seen_at == jobs[0].last_seen_at
    assert jobs[0].first_seen_at.tzinfo is UTC
    assert jobs[0].raw_payload == {"id": "1"}


async def test_rerun_is_idempotent_and_preserves_user_state(session: Session) -> None:
    await _ingest(session, FakeSource([_raw("1"), _raw("2")]))
    job = session.exec(select(Job).where(Job.source_id == "1")).one()
    job.status = JobStatus.shortlisted
    session.add(job)
    session.commit()

    later = T0 + timedelta(hours=6)
    run = await _ingest(session, FakeSource([_raw("1", title="Senior Python Developer")]), later)

    assert (run.fetched, run.new, run.updated) == (1, 0, 1)
    jobs = session.exec(select(Job)).all()
    assert len(jobs) == 2
    session.refresh(job)
    assert job.title == "Senior Python Developer"
    assert job.status is JobStatus.shortlisted
    assert job.first_seen_at == T0 + timedelta(seconds=1)
    assert job.last_seen_at > later


async def test_same_job_twice_in_one_batch_is_stored_once(session: Session) -> None:
    run = await _ingest(session, FakeSource([_raw("1"), _raw("1")]))

    assert (run.new, run.updated) == (1, 1)
    assert len(session.exec(select(Job)).all()) == 1


async def test_source_failure_is_recorded_not_raised(session: Session) -> None:
    run = await _ingest(session, FakeSource(RuntimeError("API down")))

    assert run.status is IngestStatus.failed
    assert run.errors == 1
    assert run.error_message == "RuntimeError: API down"
    assert run.finished_at is not None
    assert session.exec(select(Job)).all() == []
