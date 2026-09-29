"""API response and request models. The frontend's TypeScript types are generated from these."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from jobfinder.models import (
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


class JobDetail(JobSummary):
    description: str
    tech_spans: list[TechSpan] = Field(
        description="Tech mentions in `description`, for highlighting"
    )
    location_raw: str | None
    ir35: IR35Status
    notes: str
    last_seen_at: datetime
    score_breakdown: ScoreBreakdown | None
    listings: list[Listing]


class JobUpdate(BaseModel):
    status: JobStatus | None = None
    notes: str | None = Field(default=None, max_length=20_000)


JobSort = Literal["score", "posted", "salary", "first_seen"]


class PreferencesSaved(BaseModel):
    scored: int
    passed: int


class PreviewResult(BaseModel):
    total: int
    passed: int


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
    new_per_day: list[DayCount]
    per_source: list[NamedCount]
    status_counts: list[NamedCount]
