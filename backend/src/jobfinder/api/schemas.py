"""API response and request models. The frontend's TypeScript types are generated from these."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from jobfinder.applications.aids import CoverLetterPlan
from jobfinder.enrichment.schemas import JobExtraction
from jobfinder.models import (
    ApplicationStatus,
    ContractType,
    IngestStatus,
    IR35Status,
    JobStatus,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
)


class Salary(BaseModel):
    min: float | None
    max: float | None
    period: SalaryPeriod
    currency: str | None
    annual_min: float | None
    annual_max: float | None


class JobSummary(BaseModel):
    id: int
    title: str
    company_name: str
    location: str | None
    region: str | None
    remote_policy: RemotePolicy
    contract_type: ContractType
    seniority: Seniority | None
    salary: Salary
    tech_stack: list[str]
    score: float | None
    filtered_out: bool
    status: JobStatus
    posted_at: datetime | None
    first_seen_at: datetime
    url: str
    sources: list[str] = Field(description="Every source listing this job, primary first")
    is_agency: bool = Field(description="Posted by a recruitment agency, not the employer")


class JobPage(BaseModel):
    items: list[JobSummary]
    total: int
    limit: int
    offset: int


class Factor(BaseModel):
    score: float = Field(ge=0, le=1)
    weight: float
    points: float
    detail: str


class ScoreBreakdown(BaseModel):
    total: float
    passed: bool
    excluded_by: list[str]
    factors: dict[str, Factor]


class Listing(BaseModel):
    source: str
    url: str
    first_seen_at: datetime
    last_seen_at: datetime


class TechSpan(BaseModel):
    tech: str
    start: int
    end: int


class SicCode(BaseModel):
    code: str
    description: str | None


class CompanyOut(BaseModel):
    name: str
    lookup_status: str = Field(description="pending | matched | not_found | error")
    registered_name: str | None
    companies_house_number: str | None
    companies_house_url: str | None
    company_status: str | None
    company_type: str | None
    incorporated_on: date | None
    age_years: int | None
    sic_codes: list[SicCode]
    registered_address: str | None
    active_officers: int | None
    is_recruiter: bool
    industry: str | None
    summary: str | None


class ApplicationEventOut(BaseModel):
    from_status: ApplicationStatus | None
    to_status: ApplicationStatus
    at: datetime


class ApplicationOut(BaseModel):
    id: int
    job_id: int
    status: ApplicationStatus
    created_at: datetime
    updated_at: datetime
    applied_at: datetime | None
    cv_version: str | None
    next_action: str | None
    next_action_on: date | None
    events: list[ApplicationEventOut]


class TrackerCard(BaseModel):
    application: ApplicationOut
    job: JobSummary


class ApplicationCreate(BaseModel):
    job_id: int


class ApplicationUpdate(BaseModel):
    status: ApplicationStatus | None = None
    cv_version: str | None = Field(default=None, max_length=200)
    next_action: str | None = Field(default=None, max_length=300)
    next_action_on: date | None = None
    # Defaults to None, not False: openapi-typescript makes fields with non-null defaults required.
    clear_next_action: bool | None = Field(default=None, description="Remove the next action")


class RequirementOut(BaseModel):
    text: str
    met: bool


class PointerOut(BaseModel):
    kind: Literal["strength", "gap", "company", "practical"]
    text: str


class ApplicationAids(BaseModel):
    requirements: list[RequirementOut]
    requirements_source: Literal["llm", "advert", "none"]
    pointers: list[PointerOut]
    plan: CoverLetterPlan | None
    llm_available: bool
    profile_set: bool


class RequirementChecks(BaseModel):
    checks: dict[str, bool]


class Features(BaseModel):
    sources: list[str] = Field(description="Job sources with credentials configured")
    companies_house: bool
    llm: bool
    notifications: bool
    scheduler: bool


class JobDetail(JobSummary):
    application: ApplicationOut | None
    company: CompanyOut | None
    extraction: JobExtraction | None = Field(description="LLM-extracted facts, when enabled")
    description: str = Field(description="The pasted advert if there is one, else the source's")
    description_pasted: bool = Field(description="`description` was pasted by the user")
    notice: str | None = Field(
        default=None,
        description="Something to tell the user about this change, e.g. a skipped LLM step",
    )
    tech_spans: list[TechSpan] = Field(
        description="Tech mentions in `description`, for highlighting"
    )
    location_raw: str | None
    ir35: IR35Status
    notes: str
    last_seen_at: datetime
    score_breakdown: ScoreBreakdown | None
    listings: list[Listing]


class AdvertText(BaseModel):
    text: str = Field(min_length=1, max_length=50_000)


class JobUpdate(BaseModel):
    status: JobStatus | None = None
    notes: str | None = Field(default=None, max_length=20_000)


JobSort = Literal["score", "posted", "salary", "first_seen"]


class PreferencesSaved(BaseModel):
    scored: int
    passed: int
    unknown_tech: list[str] = Field(description="Tech names the keyword dictionary doesn't know")


class PreviewResult(BaseModel):
    total: int
    passed: int
    currently_passing: int = Field(description="Jobs passing the saved preferences")
    unknown_tech: list[str] = Field(description="Tech names the keyword dictionary doesn't know")


class TechNames(BaseModel):
    names: list[str] = Field(description="Canonical tech names the scorer recognises")


class IngestRequest(BaseModel):
    sources: list[str] | None = Field(default=None, description="Default: every source")
    keywords: str | None = Field(
        default=None, description="One-off search. Default: your saved searches"
    )
    location: str | None = None
    distance_miles: int | None = Field(default=None, ge=0)
    since_days: int | None = Field(default=None, ge=1)


class IngestStarted(BaseModel):
    sources: list[str]


class IngestRunOut(BaseModel):
    id: int
    source: str
    search: str
    trigger: str
    status: IngestStatus
    started_at: datetime
    finished_at: datetime | None
    fetched: int
    new: int
    merged: int
    updated: int
    errors: int
    error_message: str | None


class IngestRuns(BaseModel):
    running: bool
    next_scheduled_run: datetime | None = Field(description="None when the scheduler is off")
    runs: list[IngestRunOut]


class DayCount(BaseModel):
    day: date
    count: int


class NamedCount(BaseModel):
    name: str
    count: int


class Stats(BaseModel):
    total_jobs: int
    passing_jobs: int
    llm_spent_this_month_usd: float
    llm_monthly_budget_usd: float
    application_funnel: list[NamedCount] = Field(
        description="Applications by tracker stage, in stage order"
    )
    new_per_day: list[DayCount]
    per_source: list[NamedCount]
    status_counts: list[NamedCount]


SourceState = Literal["ok", "stale", "failing", "backing_off", "never_run", "not_configured"]


class SourceHealth(BaseModel):
    name: str
    state: SourceState
    problem: str | None = Field(description="Why it can't run, e.g. a missing setting")
    last_run_at: datetime | None
    last_status: IngestStatus | None
    last_error: str | None = Field(description="Error from the latest failed run in the streak")
    last_success_at: datetime | None
    consecutive_failures: int
    backoff_until: datetime | None = Field(description="Scheduler skips it until then")
    runs_7d: int
    failed_7d: int
    fetched_7d: int
    new_7d: int


class CompaniesHouseHealth(BaseModel):
    configured: bool
    key_warning: str | None
    matched: int
    not_found: int
    errors: int
    pending: int
    last_lookup_at: datetime | None


class LlmHealth(BaseModel):
    configured: bool
    model: str
    spent_this_month_usd: float
    monthly_budget_usd: float
    calls_this_month: int
    failed_calls_this_month: int


class SchedulerHealth(BaseModel):
    enabled: bool = Field(description="ENABLE_SCHEDULER")
    running_here: bool = Field(description="This process schedules fetches")
    running_elsewhere: bool = Field(description="Another process on this database does")
    times: list[str] = Field(description="Daily fetch times (HH:MM, local); empty: interval")
    timezone: str
    interval_hours: float | None = Field(description="Set when there are no fixed times")
    next_run: datetime | None
    last_cycle_at: datetime | None
    last_cycle_outcome: str | None
    last_cycle_error: str | None


class BackupHealth(BaseModel):
    directory: str
    automatic: bool = Field(description="Taken by this process's scheduler")
    interval_hours: float
    keep: int
    count: int
    latest_at: datetime | None
    latest_size_bytes: int | None


class SystemStatus(BaseModel):
    sources: list[SourceHealth]
    companies_house: CompaniesHouseHealth
    llm: LlmHealth
    notifications: bool
    scheduler: SchedulerHealth
    backups: BackupHealth
