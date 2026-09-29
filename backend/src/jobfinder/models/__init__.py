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
from jobfinder.models.tables import Application, Company, IngestRun, Job

__all__ = [
    "Application",
    "ApplicationStatus",
    "Company",
    "ContractType",
    "IR35Status",
    "IngestRun",
    "IngestStatus",
    "Job",
    "JobStatus",
    "RemotePolicy",
    "SalaryPeriod",
]
