from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, UniqueConstraint
from sqlmodel import Field, SQLModel

from jobfinder.models.enums import (
    ApplicationStatus,
    ContractType,
    IngestStatus,
    IR35Status,
    JobStatus,
    RemotePolicy,
    SalaryPeriod,
)
from jobfinder.models.types import UTCDateTime


class Company(SQLModel, table=True):
    """An employer (or agency) as named in job ads, enriched from Companies House.

    Keyed by `key` (normalised name, see pipeline.normalise.company_key), so "Acme Ltd"
    and "ACME LIMITED" share one row. `name` is the name as first seen.
    """

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    key: str = Field(default="", index=True)
    lookup_status: str = "pending"  # pending | matched | not_found | error
    looked_up_at: datetime | None = Field(default=None, sa_type=UTCDateTime)

    companies_house_number: str | None = Field(default=None, index=True)
    registered_name: str | None = None
    company_status: str | None = None  # active, dissolved, liquidation, ...
    company_type: str | None = None  # ltd, plc, llp, ...
    active_officers: int | None = None
    is_recruiter: bool = False
    website: str | None = None
    size: str | None = None
    industry: str | None = None
    sic_codes: list[str] = Field(default_factory=list, sa_type=JSON)
    incorporated_on: date | None = None
    registered_address: str | None = None
    summary: str | None = None
    summarised_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    notes: str = ""
    updated_at: datetime | None = Field(default=None, sa_type=UTCDateTime)


class Job(SQLModel, table=True):
    """One real-world job. It may be listed on several sources (see JobListing).

    `source`, `source_id` and `url` belong to the primary listing, the one first seen.
    """

    __table_args__ = (UniqueConstraint("source", "source_id"),)

    id: int | None = Field(default=None, primary_key=True)
    source: str = Field(index=True)
    source_id: str
    url: str
    title: str
    company_name: str = Field(index=True)
    company_key: str = Field(default="", index=True)
    company_id: int | None = Field(default=None, foreign_key="company.id")

    location_raw: str | None = None
    location_normalised: str | None = None
    region: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    remote_policy: RemotePolicy = RemotePolicy.unknown

    # Salary as the source states it (or as parsed from text), plus annual GBP equivalents.
    salary_min: float | None = None
    salary_max: float | None = None
    salary_period: SalaryPeriod = SalaryPeriod.unknown
    salary_currency: str | None = None
    salary_annual_min: float | None = None
    salary_annual_max: float | None = None

    contract_type: ContractType = ContractType.unknown
    ir35: IR35Status = IR35Status.unknown
    seniority: str | None = None
    tech_stack: list[str] = Field(default_factory=list, sa_type=JSON)
    description: str = ""

    posted_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    first_seen_at: datetime = Field(sa_type=UTCDateTime)
    last_seen_at: datetime = Field(sa_type=UTCDateTime)

    dedupe_hash: str | None = Field(default=None, index=True)
    score: float | None = Field(default=None, index=True)
    score_breakdown: dict[str, Any] | None = Field(default=None, sa_type=JSON)
    # True when a hard filter excludes the job. Kept (not deleted) so the UI can explain why.
    filtered_out: bool = Field(default=False, index=True)
    status: JobStatus = Field(default=JobStatus.new, index=True)
    notes: str = ""
    # When this job went out in a notification digest. Each job is notified at most once.
    notified_at: datetime | None = Field(default=None, sa_type=UTCDateTime)

    # LLM extraction (enrichment.extract.JobExtraction as JSON), plus a hash of the text it
    # was extracted from, so a changed description is re-extracted.
    llm_extraction: dict[str, Any] | None = Field(default=None, sa_type=JSON)
    llm_input_hash: str | None = None

    # Application aids: which requirements you meet (requirement text -> ticked), and an
    # optional LLM cover-letter plan (applications.aids.CoverLetterPlan as JSON).
    requirement_checks: dict[str, bool] = Field(default_factory=dict, sa_type=JSON)
    cover_letter_plan: dict[str, Any] | None = Field(default=None, sa_type=JSON)

    # The full advert, pasted by the user (alert emails only carry a snippet). Kept apart
    # from `description`, which ingest rewrites on every sighting, so it's never clobbered.
    pasted_description: str | None = None

    @property
    def advert_text(self) -> str:
        """The advert as everything should read it: the pasted text when there is one."""
        return self.pasted_description or self.description


class JobListing(SQLModel, table=True):
    """One source's posting of a Job. Duplicates across boards share a job_id."""

    __table_args__ = (UniqueConstraint("source", "source_id"),)

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    source: str
    source_id: str
    url: str
    first_seen_at: datetime = Field(sa_type=UTCDateTime)
    last_seen_at: datetime = Field(sa_type=UTCDateTime)
    # Source response kept verbatim so later pipeline stages can be re-run without refetching.
    raw_payload: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)


class GeoCache(SQLModel, table=True):
    """postcodes.io lookups, including misses, keyed by the lower-cased query."""

    query: str = Field(primary_key=True)
    found: bool
    name: str | None = None
    region: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    fetched_at: datetime = Field(sa_type=UTCDateTime)


class LlmCall(SQLModel, table=True):
    """Every LLM request, for spend tracking against the monthly budget."""

    id: int | None = Field(default=None, primary_key=True)
    purpose: str = Field(index=True)
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    outcome: str = "ok"  # ok | refused | error
    created_at: datetime = Field(sa_type=UTCDateTime, index=True)


class LlmCache(SQLModel, table=True):
    """LLM results keyed by a hash of (purpose, prompt version, model, input)."""

    key: str = Field(primary_key=True)
    purpose: str
    response: dict[str, Any] = Field(sa_type=JSON)
    created_at: datetime = Field(sa_type=UTCDateTime)


class UserPreferences(SQLModel, table=True):
    """Single row (id=1) holding `scoring.preferences.Preferences` as JSON.

    JSON rather than columns: the Pydantic model is the schema, and adding a preference
    with a default needs no migration.
    """

    id: int = Field(default=1, primary_key=True)
    data: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)
    updated_at: datetime = Field(sa_type=UTCDateTime)


class Application(SQLModel, table=True):
    """Your progress on one job, shown on the tracker. Notes live on the Job (Job.notes).

    Created when a job is shortlisted or marked applied; see applications.workflow.
    """

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", unique=True)
    status: ApplicationStatus = ApplicationStatus.shortlisted
    created_at: datetime = Field(sa_type=UTCDateTime)
    updated_at: datetime = Field(sa_type=UTCDateTime)
    applied_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    cv_version: str | None = None
    next_action: str | None = None  # e.g. "Chase recruiter", "Prepare system design"
    next_action_on: date | None = None


class ApplicationEvent(SQLModel, table=True):
    """Each status change, for the timeline and the funnel."""

    id: int | None = Field(default=None, primary_key=True)
    application_id: int = Field(foreign_key="application.id", index=True)
    from_status: ApplicationStatus | None = None
    to_status: ApplicationStatus
    at: datetime = Field(sa_type=UTCDateTime)


class IngestRun(SQLModel, table=True):
    """One source's fetch within an ingest run."""

    id: int | None = Field(default=None, primary_key=True)
    source: str = Field(index=True)
    # Saved search name. Each (source, search) pair has its own fetch window.
    search: str = Field(default="", index=True)
    trigger: str
    status: IngestStatus = IngestStatus.running
    started_at: datetime = Field(sa_type=UTCDateTime)
    finished_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    fetched: int = 0
    new: int = 0
    merged: int = 0
    updated: int = 0
    errors: int = 0
    error_message: str | None = None


class SchedulerCycle(SQLModel, table=True):
    """One scheduled fetch cycle (all sources, all saved searches). The scheduler's watchdog
    compares the latest `started_at` with the schedule to decide whether a cycle is due, so
    a cycle is recorded even when every source was skipped. Manual fetches aren't cycles."""

    id: int | None = Field(default=None, primary_key=True)
    started_at: datetime = Field(sa_type=UTCDateTime, index=True)
    finished_at: datetime | None = Field(default=None, sa_type=UTCDateTime)
    outcome: str = "running"  # running | ok | error
    sources_run: int = 0
    error_message: str | None = None
