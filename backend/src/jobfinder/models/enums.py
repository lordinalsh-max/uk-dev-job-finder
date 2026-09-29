"""Enums stored as strings. Member names equal their values (SQLAlchemy persists names)."""

from enum import StrEnum


class RemotePolicy(StrEnum):
    onsite = "onsite"
    hybrid = "hybrid"
    remote = "remote"
    unknown = "unknown"


class SalaryPeriod(StrEnum):
    annual = "annual"
    daily = "daily"
    hourly = "hourly"
    unknown = "unknown"


class ContractType(StrEnum):
    permanent = "permanent"
    contract = "contract"
    temporary = "temporary"
    unknown = "unknown"


class IR35Status(StrEnum):
    inside = "inside"
    outside = "outside"
    unknown = "unknown"


class JobStatus(StrEnum):
    """Triage state of a job on the dashboard."""

    new = "new"
    shortlisted = "shortlisted"
    dismissed = "dismissed"
    applied = "applied"


class ApplicationStatus(StrEnum):
    new = "new"
    shortlisted = "shortlisted"
    applied = "applied"
    interviewing = "interviewing"
    offer = "offer"
    rejected = "rejected"
    withdrawn = "withdrawn"


class IngestStatus(StrEnum):
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
