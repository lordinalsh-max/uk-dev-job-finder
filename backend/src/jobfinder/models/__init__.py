"""SQLModel tables and shared enums. Importing this registers every table on SQLModel.metadata."""

from jobfinder.models.enums import (
    ApplicationStatus,
    ContractType,
    IngestStatus,
    IR35Status,
    JobStatus,
    RemotePolicy,
    SalaryPeriod,
)
from jobfinder.models.tables import Application, Company, GeoCache, IngestRun, Job, JobListing

__all__ = [
    "Application",
    "ApplicationStatus",
    "Company",
    "ContractType",
    "GeoCache",
    "IR35Status",
    "IngestRun",
    "IngestStatus",
    "Job",
    "JobListing",
    "JobStatus",
    "RemotePolicy",
    "SalaryPeriod",
]
