"""fetch -> normalise -> dedupe -> store, logged as one IngestRun per source."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, col, select

from jobfinder.models import IngestRun, IngestStatus, JobListing
from jobfinder.pipeline.location import Geocoder
from jobfinder.pipeline.normalised import normalise_job
from jobfinder.pipeline.store import store_jobs
from jobfinder.sources.base import JobSource, SearchQuery

logger = logging.getLogger(__name__)

DEFAULT_LOOKBACK = timedelta(days=7)
# Re-fetch a little before the last run: Reed dates are day-granular and boards backfill.
RUN_OVERLAP = timedelta(days=1)


def utcnow() -> datetime:
    return datetime.now(UTC)


def default_since(session: Session, source: str, now: datetime, search: str = "") -> datetime:
    """Start of the fetch window: this (source, search)'s last successful run minus overlap,
    else a week ago."""
    last = session.exec(
        select(IngestRun)
        .where(
            col(IngestRun.source) == source,
            col(IngestRun.search) == search,
            col(IngestRun.status) == IngestStatus.succeeded,
        )
        .order_by(col(IngestRun.started_at).desc())
    ).first()
    if last is None:
        return now - DEFAULT_LOOKBACK
    return max(last.started_at - RUN_OVERLAP, now - DEFAULT_LOOKBACK * 4)


async def run_ingest(
    session: Session,
    source: JobSource,
    query: SearchQuery,
    since: datetime,
    *,
    geocoder: Geocoder,
    trigger: str,
    search: str = "",
    now: Callable[[], datetime] = utcnow,
) -> IngestRun:
    """Run one source through the pipeline. Failures are recorded on the run, not raised.

    Idempotent: listings are keyed on (source, source_id), so re-running updates
    rather than duplicates.
    """
    run = IngestRun(source=source.name, search=search, trigger=trigger, started_at=now())
    session.add(run)
    session.commit()
    logger.info("ingest %s/%s started (since %s)", source.name, search, since.isoformat())

    known_ids = frozenset(
        session.exec(
            select(JobListing.source_id).where(col(JobListing.source) == source.name)
        ).all()
    )
    try:
        raw_jobs = await source.fetch(query, since, known_ids)
        normalised = [await normalise_job(raw, geocoder) for raw in raw_jobs]
        result = store_jobs(session, normalised, now())
    except Exception as exc:
        session.rollback()
        logger.exception("ingest %s failed", source.name)
        run.status = IngestStatus.failed
        run.errors = 1
        run.error_message = f"{type(exc).__name__}: {exc}"
    else:
        run.status = IngestStatus.succeeded
        run.fetched = len(raw_jobs)
        run.new = result.new
        run.merged = result.merged
        run.updated = result.updated

    finished = run.finished_at = now()
    session.add(run)
    session.commit()
    session.refresh(run)
    duration = (finished - run.started_at).total_seconds()
    logger.info(
        "ingest %s/%s %s",
        run.source,
        search,
        run.status.value,
        extra={
            "source": run.source,
            "search": search,
            "trigger": trigger,
            "status": run.status.value,
            "fetched": run.fetched,
            "new": run.new,
            "merged": run.merged,
            "updated": run.updated,
            "duration_s": round(duration, 2),
            "error": run.error_message,
        },
    )
    return run
