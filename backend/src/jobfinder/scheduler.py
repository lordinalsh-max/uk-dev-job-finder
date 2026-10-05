"""Scheduled fetches and backups (APScheduler 3.x, in the API process).

A watchdog job ticks every few minutes and asks the schedule (`core/schedule.py`) whether a
fetch cycle is due, comparing with the last recorded `SchedulerCycle`. Missed slots (PC
asleep, app restarted) therefore run as soon as the app is back, rather than relying on a
timer surviving sleep. Backups are checked on the same tick.

Only one process per database schedules: the first to take the scheduler file lock. Others
(a dev server, a second instance) serve the API without scheduling.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler  # type: ignore[import-untyped]
from apscheduler.triggers.interval import IntervalTrigger  # type: ignore[import-untyped]
from sqlmodel import Session, col, func, select

from jobfinder.core.backup import backup_database, list_backups
from jobfinder.core.config import Settings, get_settings
from jobfinder.core.db import get_engine
from jobfinder.core.locks import FileLock, lock_path
from jobfinder.models import IngestRun, IngestStatus, SchedulerCycle
from jobfinder.notifications import (
    Notifier,
    build_notifier,
    notify_new_matches,
    source_failing_alert,
    source_stale_alert,
)
from jobfinder.pipeline.ingest import utcnow
from jobfinder.pipeline.runner import (
    IngestSummary,
    exclusive_ingest,
    failure_streak,
    http_client,
    ingest_sources,
)
from jobfinder.scoring.preferences import load_preferences
from jobfinder.sources.registry import SOURCE_NAMES

logger = logging.getLogger(__name__)

WATCHDOG_JOB_ID = "watchdog"
WATCHDOG_EVERY = timedelta(minutes=5)
STARTUP_DELAY = timedelta(minutes=1)
ALERT_AFTER_FAILURES = 3
# A source is stale when its last success is older than this many cycles.
STALE_AFTER_CYCLES = 2

_scheduler: AsyncIOScheduler | None = None
_scheduler_lock: FileLock | None = None


def last_cycle(session: Session) -> SchedulerCycle | None:
    return session.exec(
        select(SchedulerCycle).order_by(col(SchedulerCycle.started_at).desc())
    ).first()


def last_success(session: Session, source: str) -> datetime | None:
    found: datetime | None = session.exec(
        select(func.max(IngestRun.started_at)).where(
            col(IngestRun.source) == source, col(IngestRun.status) == IngestStatus.succeeded
        )
    ).one()
    return found


def stale_since(last_ok: datetime | None, cycle: timedelta) -> datetime | None:
    """When a source with this last success counts as stale (None if it never succeeded:
    "never run" and "failing" are reported separately)."""
    return last_ok + cycle * STALE_AFTER_CYCLES if last_ok is not None else None


async def notify_after_run(
    session: Session,
    notifier: Notifier,
    summary: IngestSummary,
    settings: Settings,
    previous_cycle_at: datetime | None = None,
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

    alerts = []
    for source in {o.source for o in summary.outcomes if o.run_id is not None}:
        streak = failure_streak(session, source)
        # Exactly at the threshold, so a long outage alerts once rather than every cycle.
        if streak.count == ALERT_AFTER_FAILURES and streak.last is not None:
            alerts.append(
                source_failing_alert(
                    source, streak.count, streak.last.error_message, settings.app_url
                )
            )

    # Staleness catches what failure alerts can't: a source that stopped running at all
    # (backing off for days, or its searches no longer include it). Alert in the cycle
    # where the threshold is crossed, so each stale period alerts once.
    cycle = settings.schedule().cycle
    for source in {o.source for o in summary.outcomes if o.configured}:
        last_ok = last_success(session, source)
        stale_at = stale_since(last_ok, cycle)
        if last_ok is None or stale_at is None or stale_at > now:
            continue
        if previous_cycle_at is None or previous_cycle_at < stale_at:
            alerts.append(source_stale_alert(source, last_ok, settings.app_url))

    for alert in {a.title: a for a in alerts}.values():
        try:
            await notifier.send(alert)
        except Exception:
            logger.exception("sending source alert failed")


async def scheduled_ingest() -> IngestSummary | None:
    """One scheduled cycle: every saved search on every configured source, then notify.
    Recorded as a SchedulerCycle. Returns None, recording nothing, if an ingest is already
    running in this or another process (the watchdog tries again on its next tick)."""
    settings = get_settings()
    async with exclusive_ingest(settings) as acquired:
        if not acquired:
            logger.info("scheduled fetch postponed: another fetch is running")
            return None
        with Session(get_engine()) as session:
            previous = last_cycle(session)
            previous_at = previous.started_at if previous else None
            cycle = SchedulerCycle(started_at=utcnow())
            session.add(cycle)
            session.commit()
            logger.info("scheduled fetch cycle started", extra={"cycle_id": cycle.id})
            try:
                async with http_client() as client:
                    summary = await ingest_sources(
                        session,
                        client,
                        settings,
                        list(SOURCE_NAMES),
                        load_preferences(session).searches,
                        trigger="scheduler",
                        respect_backoff=True,
                    )
                    notifier = build_notifier(settings, client)
                    if notifier is not None:
                        await notify_after_run(session, notifier, summary, settings, previous_at)
            except Exception as exc:
                session.rollback()
                cycle.outcome = "error"
                cycle.error_message = f"{type(exc).__name__}: {exc}"
                cycle.finished_at = utcnow()
                session.add(cycle)
                session.commit()
                logger.exception("scheduled fetch cycle failed", extra={"cycle_id": cycle.id})
                return None
            cycle.outcome = "ok"
            cycle.sources_run = len({o.source for o in summary.outcomes if o.run_id is not None})
            cycle.finished_at = utcnow()
            session.add(cycle)
            session.commit()
            logger.info(
                "scheduled fetch cycle finished",
                extra={"cycle_id": cycle.id, "sources_run": cycle.sources_run},
            )
    return summary


def backup_due(settings: Settings, now: datetime) -> bool:
    if settings.backup_interval_hours <= 0:
        return False
    backups = list_backups(settings.backup_dir)
    if not backups:
        return True
    return now - backups[0].taken_at >= timedelta(hours=settings.backup_interval_hours)


def scheduled_backup() -> None:
    """A failure is logged, never raised."""
    settings = get_settings()
    try:
        backup_database(settings.database_url, settings.backup_dir, settings.backup_keep, utcnow())
    except Exception:
        logger.exception("scheduled backup failed")


async def watchdog() -> None:
    """Run whatever is due. Never raises, so one bad tick doesn't stop the next."""
    settings = get_settings()
    try:
        with Session(get_engine()) as session:
            previous = last_cycle(session)
        if settings.schedule().due(previous.started_at if previous else None, utcnow()):
            await scheduled_ingest()
        if backup_due(settings, utcnow()):
            await asyncio.to_thread(scheduled_backup)
    except Exception:
        logger.exception("scheduler watchdog failed")


def start_scheduler(settings: Settings) -> AsyncIOScheduler | None:
    """Start scheduling, unless another process on this database already is."""
    global _scheduler, _scheduler_lock
    lock = FileLock(lock_path(settings.database_url, "scheduler"))
    if not lock.acquire():
        logger.warning("scheduler not started: another process is already scheduling fetches")
        return None
    scheduler = AsyncIOScheduler(timezone=UTC)
    scheduler.add_job(
        watchdog,
        IntervalTrigger(seconds=WATCHDOG_EVERY.total_seconds(), timezone=UTC),
        id=WATCHDOG_JOB_ID,
        next_run_time=datetime.now(UTC) + STARTUP_DELAY,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=int(WATCHDOG_EVERY.total_seconds()),
    )
    scheduler.start()
    _scheduler, _scheduler_lock = scheduler, lock
    schedule = settings.schedule()
    logger.info(
        "scheduler started",
        extra={
            "times": settings.ingest_times or None,
            "timezone": settings.timezone,
            "interval_hours": None if schedule.times else settings.ingest_interval_hours,
        },
    )
    return scheduler


def stop_scheduler() -> None:
    global _scheduler, _scheduler_lock
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
    if _scheduler_lock is not None:
        _scheduler_lock.release()
        _scheduler_lock = None


def scheduler_running() -> bool:
    """Whether this process owns the scheduler."""
    return _scheduler is not None


def scheduler_running_elsewhere(settings: Settings) -> bool:
    if _scheduler is not None:
        return False
    return FileLock(lock_path(settings.database_url, "scheduler")).is_locked_elsewhere()


def next_run_time(session: Session, settings: Settings) -> datetime | None:
    """When this process will next start a scheduled cycle (None if it isn't scheduling)."""
    if _scheduler is None:
        return None
    previous = last_cycle(session)
    return settings.schedule().next_run(previous.started_at if previous else None, utcnow())
