from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, or_
from sqlmodel import Session, col, select

from jobfinder.api.deps import LlmClientDep, SessionDep
from jobfinder.api.schemas import (
    AdvertText,
    ApplicationEventOut,
    ApplicationOut,
    CompanyOut,
    JobDetail,
    JobPage,
    JobSort,
    JobSummary,
    JobUpdate,
    Listing,
    Salary,
    ScoreBreakdown,
    SicCode,
    TechSpan,
)
from jobfinder.applications.aids import tidy_pasted_advert
from jobfinder.applications.workflow import application_for, set_job_status
from jobfinder.core.config import get_settings
from jobfinder.enrichment.companies_house import SIC_DESCRIPTIONS
from jobfinder.enrichment.extract import extract_job
from jobfinder.enrichment.keywords import tech_spans
from jobfinder.enrichment.llm import LlmClient, LlmService
from jobfinder.enrichment.schemas import JobExtraction
from jobfinder.models import (
    Application,
    ApplicationEvent,
    Company,
    Job,
    JobListing,
    JobStatus,
    RemotePolicy,
    Seniority,
)
from jobfinder.pipeline.ingest import utcnow
from jobfinder.scoring.apply import rescore_job
from jobfinder.scoring.preferences import load_preferences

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


def _company_out(company: Company, today: date) -> CompanyOut:
    number = company.companies_house_number
    incorporated = company.incorporated_on
    return CompanyOut(
        name=company.name,
        lookup_status=company.lookup_status,
        registered_name=company.registered_name,
        companies_house_number=number,
        companies_house_url=(
            f"https://find-and-update.company-information.service.gov.uk/company/{number}"
            if number
            else None
        ),
        company_status=company.company_status,
        company_type=company.company_type,
        incorporated_on=incorporated,
        age_years=(today - incorporated).days // 365 if incorporated else None,
        sic_codes=[SicCode(code=c, description=SIC_DESCRIPTIONS.get(c)) for c in company.sic_codes],
        registered_address=company.registered_address,
        active_officers=company.active_officers,
        is_recruiter=company.is_recruiter,
        industry=company.industry,
        summary=company.summary,
    )


def _agencies(session: SessionDep, jobs: Sequence[Job]) -> set[int]:
    """IDs of the given jobs' companies that are recruitment agencies."""
    ids = {job.company_id for job in jobs if job.company_id is not None}
    if not ids:
        return set()
    rows = session.exec(
        select(Company.id).where(col(Company.id).in_(ids), col(Company.is_recruiter))
    ).all()
    return {row for row in rows if row is not None}


def _summary_fields(job: Job, sources: list[str], is_agency: bool) -> dict[str, Any]:
    assert job.id is not None
    return {
        "is_agency": is_agency,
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


def job_summary(session: Session, job: Job) -> JobSummary:
    assert job.id is not None
    listings = _listings(session, [job.id])[job.id]
    return JobSummary(
        **_summary_fields(
            job, [li.source for li in listings], job.company_id in _agencies(session, [job])
        )
    )


def application_out(session: Session, app: Application) -> ApplicationOut:
    assert app.id is not None
    events = session.exec(
        select(ApplicationEvent)
        .where(col(ApplicationEvent.application_id) == app.id)
        .order_by(col(ApplicationEvent.at), col(ApplicationEvent.id))
    ).all()
    return ApplicationOut(
        id=app.id,
        job_id=app.job_id,
        status=app.status,
        created_at=app.created_at,
        updated_at=app.updated_at,
        applied_at=app.applied_at,
        cv_version=app.cv_version,
        next_action=app.next_action,
        next_action_on=app.next_action_on,
        events=[
            ApplicationEventOut(from_status=e.from_status, to_status=e.to_status, at=e.at)
            for e in events
        ],
    )


def _detail(session: SessionDep, job: Job, notice: str | None = None) -> JobDetail:
    assert job.id is not None
    listings = _listings(session, [job.id])[job.id]
    company = session.get(Company, job.company_id) if job.company_id else None
    app = application_for(session, job)
    return JobDetail(
        **_summary_fields(
            job, [listing.source for listing in listings], bool(company and company.is_recruiter)
        ),
        application=application_out(session, app) if app else None,
        company=_company_out(company, utcnow().date()) if company else None,
        extraction=(
            JobExtraction.model_validate(job.llm_extraction) if job.llm_extraction else None
        ),
        description=job.advert_text,
        description_pasted=job.pasted_description is not None,
        notice=notice,
        tech_spans=[
            TechSpan(tech=tech, start=start, end=end)
            for tech, start, end in tech_spans(job.advert_text)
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
                col(Job.pasted_description).icontains(term, autoescape=True),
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
    agencies = _agencies(session, jobs)
    items = [
        JobSummary(
            **_summary_fields(
                job, [li.source for li in listings[job.id or 0]], job.company_id in agencies
            )
        )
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
        set_job_status(session, job, update.status, utcnow())
    if update.notes is not None:
        job.notes = update.notes
    session.add(job)
    session.commit()
    session.refresh(job)
    return _detail(session, job)


async def _advert_changed(session: Session, job: Job, llm: LlmClient | None) -> str | None:
    """After the advert text changes: drop the plan built from the old text, re-extract
    (one LLM call, if configured) and rescore. Returns a notice if extraction didn't run."""
    job.cover_letter_plan = None
    now = utcnow()
    prefs = load_preferences(session)
    rescore_job(job, prefs, now)
    notice = None
    if llm is not None and job.advert_text:
        settings = get_settings()
        service = LlmService(
            session,
            llm,
            model=settings.llm_model,
            monthly_budget_usd=settings.llm_monthly_budget_usd,
            max_calls=1,
            now=now,
        )
        if await extract_job(session, service, job):
            rescore_job(job, prefs, now)  # extraction can fill seniority, IR35, work pattern
        else:
            reason = service.stopped_reason or "the model declined or the API failed"
            notice = f"Saved, but LLM extraction didn't run: {reason}."
    session.add(job)
    session.commit()
    session.refresh(job)
    return notice


@router.put("/jobs/{job_id}/advert", operation_id="setAdvert")
async def set_advert(
    job_id: int, advert: AdvertText, session: SessionDep, llm: LlmClientDep
) -> JobDetail:
    """Use pasted advert text (e.g. from a LinkedIn or Indeed page, since alert emails only
    carry a snippet) for scoring, extraction and the application aids. Fetches never
    overwrite it."""
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    text = tidy_pasted_advert(advert.text)
    if not text:
        raise HTTPException(status_code=422, detail="The pasted text is empty")
    job.pasted_description = text
    notice = await _advert_changed(session, job, llm)
    return _detail(session, job, notice)


@router.delete("/jobs/{job_id}/advert", operation_id="clearAdvert")
async def clear_advert(job_id: int, session: SessionDep, llm: LlmClientDep) -> JobDetail:
    """Go back to the source's own description."""
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    job.pasted_description = None
    notice = await _advert_changed(session, job, llm)
    return _detail(session, job, notice)
