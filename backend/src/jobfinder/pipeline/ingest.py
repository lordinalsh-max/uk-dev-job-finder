import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlmodel import Session, col, select

from jobfinder.models import IngestRun, IngestStatus, Job
from jobfinder.sources.base import JobSource, RawJob, SearchQuery

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class UpsertResult:
    new: int
    updated: int


def _apply_raw(job: Job, raw: RawJob) -> None:
    """Copy source-owned fields. Never touches user state (status) or derived fields (score)."""
    job.url = raw.url
    job.title = raw.title
    job.company_name = raw.company_name
    job.location_raw = raw.location_raw
    job.salary_min = raw.salary_min
    job.salary_max = raw.salary_max
    job.salary_period = raw.salary_period
    job.salary_currency = raw.salary_currency
    job.contract_type = raw.contract_type
    job.description = raw.description
    job.posted_at = raw.posted_at
    job.raw_payload = raw.payload


def upsert_jobs(session: Session, raw_jobs: Sequence[RawJob], seen_at: datetime) -> UpsertResult:
    new = updated = 0
    for raw in raw_jobs:
        statement = select(Job).where(
            col(Job.source) == raw.source, col(Job.source_id) == raw.source_id
        )
        job = session.exec(statement).first()
        if job is None:
            job = Job(
                source=raw.source,
                source_id=raw.source_id,
                url=raw.url,
                title=raw.title,
                company_name=raw.company_name,
                first_seen_at=seen_at,
                last_seen_at=seen_at,
            )
            new += 1
        else:
            job.last_seen_at = seen_at
            updated += 1
        _apply_raw(job, raw)
        session.add(job)
    session.commit()
    return UpsertResult(new=new, updated=updated)


async def run_ingest(
    session: Session,
    source: JobSource,
    query: SearchQuery,
    since: datetime,
    *,
    trigger: str,
    now: Callable[[], datetime] = utcnow,
) -> IngestRun:
    """Fetch one source and upsert its jobs. Failures are recorded on the run, not raised."""
    run = IngestRun(source=source.name, trigger=trigger, started_at=now())
    session.add(run)
    session.commit()

    try:
        raw_jobs = await source.fetch(query, since)
        result = upsert_jobs(session, raw_jobs, now())
    except Exception as exc:
        session.rollback()
        logger.exception("ingest from %s failed", source.name)
        run.status = IngestStatus.failed
        run.errors = 1
        run.error_message = f"{type(exc).__name__}: {exc}"
    else:
        run.status = IngestStatus.succeeded
        run.fetched = len(raw_jobs)
        run.new = result.new
        run.updated = result.updated

    run.finished_at = now()
    session.add(run)
    session.commit()
    session.refresh(run)
    return run
