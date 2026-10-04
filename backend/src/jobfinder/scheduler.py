"""Periodic ingest (APScheduler 3.x, in the API process) plus notifications afterwards,
and periodic database backups."""

import logging
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler  # type: ignore[import-untyped]
from apscheduler.triggers.interval import IntervalTrigger  # type: ignore[import-untyped]
from sqlmodel import Session, col, select

from jobfinder.core.backup import backup_database, list_backups
from jobfinder.core.config import Settings, get_settings
from jobfinder.core.db import get_engine
from jobfinder.models import IngestRun
from jobfinder.notifications import (
    Notifier,
    build_notifier,
    notify_new_matches,
    source_failing_alert,
)
from jobfinder.pipeline.ingest import utcnow
from jobfinder.pipeline.runner import (
    IngestSummary,
    failure_streak,
    http_client,
    ingest_lock,
    ingest_sources,
)
from jobfinder.scoring.preferences import load_preferences
from jobfinder.sources.registry import SOURCE_NAMES

logger = logging.getLogger(__name__)

JOB_ID = "scheduled-ingest"
BACKUP_JOB_ID = "scheduled-backup"
ALERT_AFTER_FAILURES = 3
STARTUP_DELAY = timedelta(minutes=1)

_scheduler: AsyncIOScheduler | None = None


def first_run_time(last_started: datetime | None, interval: timedelta, now: datetime) -> datetime:
    """Soon after startup if a run is overdue, otherwise one interval after the last run."""
    earliest = now + STARTUP_DELAY
    if last_started is None:
        return earliest
    return max(earliest, last_started + interval)


async def notify_after_run(
    session: Session,
    notifier: Notifier,
    summary: IngestSummary,
    settings: Settings,
) -> None:
    now = utcnow()
    try:
        sent = await notify_new_matches(
            session, notifier, settings.notify_min_score, settings.app_url, now
        )
        if sent:
            logger.info("notified %d new matches", sent)
    except Exception:
        logger.exception("sending match notification failed; will retry next run")

    for source in {o.source for o in summary.outcomes if o.run_id is not None}:
        streak = failure_streak(session, source)
        # Exactly at the threshold, so a long outage alerts once rather than every cycle.
        if streak.count == ALERT_AFTER_FAILURES and streak.last is not None:
            alert = source_failing_alert(
                source, streak.count, streak.last.error_message, settings.app_url
            )
            try:
                await notifier.send(alert)
            except Exception:
                logger.exception("sending source alert failed")


async def scheduled_ingest() -> IngestSummary | None:
    """One scheduled cycle: every saved search on every configured source, then notify.
    Returns None if another ingest was already running."""
    if ingest_lock.locked():
        logger.info("scheduled ingest skipped: another ingest is running")
        return None
    settings = get_settings()
    async with ingest_lock, http_client() as client:
        with Session(get_engine()) as session:
            searches = load_preferences(session).searches
            summary = await ingest_sources(
                session,
                client,
                settings,
                list(SOURCE_NAMES),
                searches,
                trigger="scheduler",
                respect_backoff=True,
            )
            notifier = build_notifier(settings, client)
            if notifier is not None:
                await notify_after_run(session, notifier, summary, settings)
    return summary


def scheduled_backup() -> None:
    """Runs in APScheduler's thread pool; a failure is logged, never raised."""
    settings = get_settings()
    try:
        backup_database(settings.database_url, settings.backup_dir, settings.backup_keep, utcnow())
    except Exception:
        logger.exception("scheduled backup failed")


def start_scheduler(settings: Settings) -> AsyncIOScheduler:
    global _scheduler
    interval = timedelta(hours=settings.ingest_interval_hours)
    with Session(get_engine()) as session:
        last = session.exec(
            select(IngestRun.started_at).order_by(col(IngestRun.started_at).desc())
        ).first()
    scheduler = AsyncIOScheduler(timezone=UTC)
    scheduler.add_job(
        scheduled_ingest,
        IntervalTrigger(seconds=interval.total_seconds(), timezone=UTC),
        id=JOB_ID,
        next_run_time=first_run_time(last, interval, datetime.now(UTC)),
        coalesce=True,  # after sleep/downtime, run once rather than catching up
        max_instances=1,
        misfire_grace_time=int(interval.total_seconds()),
    )
    if settings.backup_interval_hours > 0:
        backup_every = timedelta(hours=settings.backup_interval_hours)
        backups = list_backups(settings.backup_dir)
        scheduler.add_job(
            scheduled_backup,
            IntervalTrigger(seconds=backup_every.total_seconds(), timezone=UTC),
            id=BACKUP_JOB_ID,
            next_run_time=first_run_time(
                backups[0].taken_at if backups else None, backup_every, datetime.now(UTC)
            ),
            coalesce=True,
            max_instances=1,
            misfire_grace_time=int(backup_every.total_seconds()),
        )
    scheduler.start()
    _scheduler = scheduler
    logger.info("scheduler started: every %sh", settings.ingest_interval_hours)
    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def next_run_time() -> datetime | None:
    if _scheduler is None:
        return None
    job = _scheduler.get_job(JOB_ID)
    run_at: datetime | None = job.next_run_time if job is not None else None
    return run_at
