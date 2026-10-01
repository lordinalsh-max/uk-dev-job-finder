from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func
from sqlmodel import col, select

from jobfinder.api.deps import SessionDep
from jobfinder.api.schemas import DayCount, NamedCount, Stats
from jobfinder.applications.workflow import TRACKER_STAGES
from jobfinder.core.config import get_settings
from jobfinder.enrichment.llm import spent_this_month
from jobfinder.models import Application, Job, JobListing
from jobfinder.pipeline.ingest import utcnow

router = APIRouter(tags=["stats"])


@router.get("/stats", operation_id="getStats")
def get_stats(session: SessionDep, days: Annotated[int, Query(ge=1, le=365)] = 30) -> Stats:
    since = utcnow() - timedelta(days=days)
    day = func.date(col(Job.first_seen_at))
    new_per_day = session.exec(
        select(day, func.count()).where(col(Job.first_seen_at) >= since).group_by(day).order_by(day)
    ).all()
    per_source = session.exec(
        select(JobListing.source, func.count()).group_by(col(JobListing.source))
    ).all()
    status_counts = session.exec(select(Job.status, func.count()).group_by(col(Job.status))).all()
    app_counts = dict(
        session.exec(
            select(Application.status, func.count()).group_by(col(Application.status))
        ).all()
    )

    return Stats(
        total_jobs=session.exec(select(func.count()).select_from(Job)).one(),
        passing_jobs=session.exec(
            select(func.count()).select_from(Job).where(col(Job.filtered_out).is_(False))
        ).one(),
        llm_spent_this_month_usd=round(spent_this_month(session, utcnow()), 4),
        llm_monthly_budget_usd=get_settings().llm_monthly_budget_usd,
        application_funnel=[
            NamedCount(name=str(stage), count=app_counts.get(stage, 0)) for stage in TRACKER_STAGES
        ],
        new_per_day=[DayCount(day=date.fromisoformat(d), count=n) for d, n in new_per_day],
        per_source=[NamedCount(name=s, count=n) for s, n in per_source],
        status_counts=[NamedCount(name=str(s), count=n) for s, n in status_counts],
    )
