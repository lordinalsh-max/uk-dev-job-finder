"""System status: each source's health, the enrichment integrations, scheduler and backups.

Read-only and cheap: nothing external is called.
"""

from datetime import datetime, timedelta

from fastapi import APIRouter
from sqlmodel import Session, col, func, select

from jobfinder.api.deps import SessionDep
from jobfinder.api.schemas import (
    BackupHealth,
    CompaniesHouseHealth,
    LlmHealth,
    SchedulerHealth,
    SourceHealth,
    SourceState,
    SystemStatus,
)
from jobfinder.core.backup import list_backups
from jobfinder.core.config import Settings, get_settings
from jobfinder.enrichment.llm import month_start, spent_this_month
from jobfinder.enrichment.run import llm_configured
from jobfinder.models import Company, IngestRun, IngestStatus, LlmCall
from jobfinder.pipeline.ingest import utcnow
from jobfinder.pipeline.runner import backoff_until, failure_streak, in_backoff
from jobfinder.scheduler import (
    last_cycle,
    next_run_time,
    scheduler_running,
    scheduler_running_elsewhere,
    stale_since,
)
from jobfinder.sources.registry import configuration_problems

router = APIRouter(tags=["system"])

WINDOW = timedelta(days=7)
# Companies House REST API keys are UUIDs. Other key types (streaming, OAuth) don't work.
CH_KEY_LENGTH = 36


def source_health(
    session: Session, name: str, problem: str | None, interval: timedelta, now: datetime
) -> SourceHealth:
    """`interval` is the schedule's cycle: it sets backoff and when a source goes stale."""
    latest = session.exec(
        select(IngestRun)
        .where(col(IngestRun.source) == name)
        .order_by(col(IngestRun.started_at).desc())
    ).first()
    last_success = session.exec(
        select(func.max(IngestRun.started_at)).where(
            col(IngestRun.source) == name, col(IngestRun.status) == IngestStatus.succeeded
        )
    ).one()
    recent = session.exec(
        select(IngestRun).where(
            col(IngestRun.source) == name, col(IngestRun.started_at) >= now - WINDOW
        )
    ).all()
    streak = failure_streak(session, name)
    until = backoff_until(streak, interval)
    backing_off = in_backoff(until, interval, now)

    state: SourceState
    if problem is not None:
        state = "not_configured"
    elif latest is None:
        state = "never_run"
    elif streak.count:
        state = "backing_off" if backing_off else "failing"
    elif (stale_at := stale_since(last_success, interval)) is not None and stale_at <= now:
        state = "stale"
    else:
        state = "ok"
    return SourceHealth(
        name=name,
        state=state,
        problem=problem,
        last_run_at=latest.started_at if latest else None,
        last_status=latest.status if latest else None,
        last_error=streak.last.error_message if streak.count and streak.last else None,
        last_success_at=last_success,
        consecutive_failures=streak.count,
        backoff_until=until if backing_off else None,
        runs_7d=len(recent),
        failed_7d=sum(run.status is IngestStatus.failed for run in recent),
        fetched_7d=sum(run.fetched for run in recent),
        new_7d=sum(run.new for run in recent),
    )


def companies_house_health(session: Session, settings: Settings) -> CompaniesHouseHealth:
    key = (
        settings.companies_house_api_key.get_secret_value()
        if settings.companies_house_api_key
        else ""
    )
    counts = dict(
        session.exec(
            select(Company.lookup_status, func.count()).group_by(col(Company.lookup_status))
        ).all()
    )
    warning = None
    if key and len(key.strip()) != CH_KEY_LENGTH:
        warning = (
            f"The key is {len(key.strip())} characters; Companies House REST API keys are "
            f"{CH_KEY_LENGTH} (a UUID). Create a REST key for the Live environment."
        )
    return CompaniesHouseHealth(
        configured=bool(key),
        key_warning=warning,
        matched=counts.get("matched", 0),
        not_found=counts.get("not_found", 0),
        errors=counts.get("error", 0),
        pending=counts.get("pending", 0),
        last_lookup_at=session.exec(select(func.max(Company.looked_up_at))).one(),
    )


def llm_health(session: Session, settings: Settings, now: datetime) -> LlmHealth:
    calls = session.exec(
        select(LlmCall.outcome, func.count())
        .where(col(LlmCall.created_at) >= month_start(now))
        .group_by(col(LlmCall.outcome))
    ).all()
    return LlmHealth(
        configured=llm_configured(settings),
        model=settings.llm_model,
        spent_this_month_usd=round(spent_this_month(session, now), 4),
        monthly_budget_usd=settings.llm_monthly_budget_usd,
        calls_this_month=sum(count for _, count in calls),
        failed_calls_this_month=sum(count for outcome, count in calls if outcome != "ok"),
    )


def backup_health(settings: Settings) -> BackupHealth:
    backups = list_backups(settings.backup_dir)
    latest = backups[0] if backups else None
    return BackupHealth(
        directory=str(settings.backup_dir),
        automatic=scheduler_running() and settings.backup_interval_hours > 0,
        interval_hours=settings.backup_interval_hours,
        keep=settings.backup_keep,
        count=len(backups),
        latest_at=latest.taken_at if latest else None,
        latest_size_bytes=latest.size_bytes if latest else None,
    )


def scheduler_health(session: Session, settings: Settings) -> SchedulerHealth:
    schedule = settings.schedule()
    cycle = last_cycle(session)
    return SchedulerHealth(
        enabled=settings.enable_scheduler,
        running_here=scheduler_running(),
        running_elsewhere=scheduler_running_elsewhere(settings),
        times=[at.strftime("%H:%M") for at in schedule.times],
        timezone=settings.timezone,
        interval_hours=None if schedule.times else settings.ingest_interval_hours,
        next_run=next_run_time(session, settings),
        last_cycle_at=cycle.started_at if cycle else None,
        last_cycle_outcome=cycle.outcome if cycle else None,
        last_cycle_error=cycle.error_message if cycle else None,
    )


@router.get("/system/status", operation_id="getSystemStatus")
async def get_system_status(session: SessionDep) -> SystemStatus:
    settings = get_settings()
    now = utcnow()
    schedule = settings.schedule()
    interval = schedule.cycle
    problems = await configuration_problems(settings)
    topic = settings.ntfy_topic
    return SystemStatus(
        sources=[
            source_health(session, name, problem, interval, now)
            for name, problem in problems.items()
        ],
        companies_house=companies_house_health(session, settings),
        llm=llm_health(session, settings, now),
        notifications=bool(topic and topic.get_secret_value()),
        scheduler=scheduler_health(session, settings),
        backups=backup_health(settings),
    )
