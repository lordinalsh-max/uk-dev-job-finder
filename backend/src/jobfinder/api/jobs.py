from collections import defaultdict
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, or_
from sqlmodel import col, select

from jobfinder.api.deps import SessionDep
from jobfinder.api.schemas import (
    JobDetail,
    JobPage,
    JobSort,
    JobSummary,
    JobUpdate,
    Listing,
    Salary,
    ScoreBreakdown,
    TechSpan,
)
from jobfinder.enrichment.keywords import tech_spans
from jobfinder.models import Job, JobListing, JobStatus, RemotePolicy, Seniority

router = APIRouter(tags=["jobs"])


def _salary(job: Job) -> Salary:
    return Salary(
        min=job.salary_min,
        max=job.salary_max,
        period=job.salary_period,
        currency=job.salary_currency,
        annual_min=job.salary_annual_min,
        annual_max=job.salary_annual_max,
    )


def _summary_fields(job: Job, sources: list[str]) -> dict[str, Any]:
    assert job.id is not None
    return {
        "id": job.id,
        "title": job.title,
        "company_name": job.company_name,
        "location": job.location_normalised or job.location_raw,
        "region": job.region,
        "remote_policy": job.remote_policy,
        "contract_type": job.contract_type,
        "seniority": Seniority(job.seniority) if job.seniority else None,
        "salary": _salary(job),
        "tech_stack": job.tech_stack,
        "score": job.score,
        "filtered_out": job.filtered_out,
        "status": job.status,
        "posted_at": job.posted_at,
        "first_seen_at": job.first_seen_at,
        "url": job.url,
        "sources": sources,
    }


def _listings(session: SessionDep, job_ids: Sequence[int]) -> dict[int, list[JobListing]]:
    grouped: dict[int, list[JobListing]] = defaultdict(list)
    rows = session.exec(
        select(JobListing).where(col(JobListing.job_id).in_(job_ids)).order_by(col(JobListing.id))
    )
    for listing in rows:
        grouped[listing.job_id].append(listing)
    return grouped


def _detail(session: SessionDep, job: Job) -> JobDetail:
    assert job.id is not None
    listings = _listings(session, [job.id])[job.id]
    return JobDetail(
        **_summary_fields(job, [listing.source for listing in listings]),
        description=job.description,
        tech_spans=[
            TechSpan(tech=tech, start=start, end=end)
            for tech, start, end in tech_spans(job.description)
        ],
        location_raw=job.location_raw,
        ir35=job.ir35,
        notes=job.notes,
        last_seen_at=job.last_seen_at,
        score_breakdown=(
            ScoreBreakdown.model_validate(job.score_breakdown) if job.score_breakdown else None
        ),
        listings=[
            Listing(
                source=listing.source,
                url=listing.url,
                first_seen_at=listing.first_seen_at,
                last_seen_at=listing.last_seen_at,
            )
            for listing in listings
        ],
    )


@router.get("/jobs", operation_id="listJobs")
def list_jobs(
    session: SessionDep,
    min_score: Annotated[float | None, Query(ge=0, le=100)] = None,
    status: Annotated[list[JobStatus] | None, Query()] = None,
    source: str | None = None,
    remote: Annotated[list[RemotePolicy] | None, Query()] = None,
    min_salary: Annotated[float | None, Query(ge=0, description="Annual GBP")] = None,
    q: Annotated[str | None, Query(max_length=200, description="Title, company, text")] = None,
    include_filtered: bool = False,
    sort: JobSort = "score",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobPage:
    """Jobs matching the filters. Excludes jobs your hard filters reject unless include_filtered."""
    best_salary = func.coalesce(col(Job.salary_annual_max), col(Job.salary_annual_min))
    conditions: list[Any] = []
    if not include_filtered:
        conditions.append(col(Job.filtered_out).is_(False))
    if min_score is not None:
        conditions.append(col(Job.score) >= min_score)
    if status:
        conditions.append(col(Job.status).in_(status))
    if remote:
        conditions.append(col(Job.remote_policy).in_(remote))
    if source:
        listed_on = select(JobListing.job_id).where(col(JobListing.source) == source)
        conditions.append(col(Job.id).in_(listed_on))
    if min_salary is not None:
        conditions.append(best_salary >= min_salary)
    if q and q.strip():
        term = q.strip()
        conditions.append(
            or_(
                col(Job.title).icontains(term, autoescape=True),
                col(Job.company_name).icontains(term, autoescape=True),
                col(Job.description).icontains(term, autoescape=True),
            )
        )

    orders: dict[str, list[Any]] = {
        "score": [col(Job.score).desc().nulls_last(), col(Job.first_seen_at).desc()],
        "posted": [col(Job.posted_at).desc().nulls_last()],
        "salary": [best_salary.desc().nulls_last()],
        "first_seen": [col(Job.first_seen_at).desc()],
    }
    order = orders[sort]

    total = session.exec(select(func.count()).select_from(Job).where(*conditions)).one()
    jobs = session.exec(
        select(Job)
        .where(*conditions)
        .order_by(*order, col(Job.id).desc())
        .offset(offset)
        .limit(limit)
    ).all()
    listings = _listings(session, [job.id for job in jobs if job.id is not None])
    items = [
        JobSummary(**_summary_fields(job, [li.source for li in listings[job.id or 0]]))
        for job in jobs
    ]
    return JobPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/jobs/{job_id}", operation_id="getJob")
def get_job(job_id: int, session: SessionDep) -> JobDetail:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return _detail(session, job)


@router.patch("/jobs/{job_id}", operation_id="updateJob")
def update_job(job_id: int, update: JobUpdate, session: SessionDep) -> JobDetail:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if update.status is not None:
        job.status = update.status
    if update.notes is not None:
        job.notes = update.notes
    session.add(job)
    session.commit()
    session.refresh(job)
    return _detail(session, job)
