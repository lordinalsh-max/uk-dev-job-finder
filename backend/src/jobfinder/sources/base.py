from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from jobfinder.models.enums import ContractType, SalaryPeriod


class SearchQuery(BaseModel):
    model_config = ConfigDict(frozen=True)

    keywords: str
    location: str | None = None
    distance_miles: int | None = None
    min_salary: int | None = None


class RawJob(BaseModel):
    """A job as one source reports it, before normalisation.

    Adapters fill structured fields only where the source provides them as
    structured data. Free-text parsing belongs in `pipeline/`.
    """

    source: str
    source_id: str
    url: str
    title: str
    company_name: str
    location_raw: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_period: SalaryPeriod = SalaryPeriod.unknown
    salary_currency: str | None = None
    contract_type: ContractType = ContractType.unknown
    description: str = ""
    posted_at: datetime | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    # True when the adapter skipped the full fetch because the job is already stored
    # (see `known_ids`). The pipeline then only marks the listing as seen.
    partial: bool = False


class SourceError(Exception):
    """A source failed. The message must be safe to log and store: no credentials or URLs."""


class JobSource(Protocol):
    name: str

    async def fetch(
        self, query: SearchQuery, since: datetime, known_ids: frozenset[str] = frozenset()
    ) -> list[RawJob]:
        """Jobs posted since `since`. Adapters may skip per-job requests for `known_ids`
        (already stored) and return them with `partial=True`."""
        ...
