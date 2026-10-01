"""SQLModel tables and shared enums. Importing this registers every table on SQLModel.metadata."""

from jobfinder.models.enums import (
    ApplicationStatus,
    ContractType,
    IngestStatus,
    IR35Status,
    JobStatus,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
)
from jobfinder.models.tables import (
    Application,
    ApplicationEvent,
    Company,
    GeoCache,
    IngestRun,
    Job,
    JobListing,
    LlmCache,
    LlmCall,
    UserPreferences,
)

__all__ = [
    "Application",
    "ApplicationEvent",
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
    "LlmCache",
    "LlmCall",
    "RemotePolicy",
    "SalaryPeriod",
    "Seniority",
    "UserPreferences",
]
