"""Adzuna job search API adapter (GB).

Docs: https://developer.adzuna.com/docs/search
- GET /v1/api/jobs/gb/search/{page}, with app_id/app_key as query params.
- what, where, distance (km), salary_min, max_days_old, sort_by=date,
  results_per_page (we use 50).
- Default limits: 25 hits/min, 250/day, 1000/week, 2500/month. We throttle to one request
  per 2.5 s and cap pages per run.
- Descriptions are truncated snippets. There is no details endpoint, and scraping the
  full page isn't allowed.
- `salary_is_predicted=1` means Adzuna estimated the salary. We drop estimates, but they
  stay in the payload.
- Terms: listings shown in the UI need a "Jobs by Adzuna" attribution.

The credentials travel in the URL, so HTTP errors are re-raised as `SourceError`
with no URL, to keep keys out of logs and IngestRun.error_message.
"""

import logging
import math
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, ConfigDict, Field
from tenacity.wait import wait_base

from jobfinder.models.enums import ContractType
from jobfinder.sources.base import RawJob, SearchQuery, SourceError
from jobfinder.sources.http import PoliteHttp

logger = logging.getLogger(__name__)

BASE_URL = "https://api.adzuna.com/v1/api/jobs/gb/search"
MAX_PAGE_SIZE = 50
KM_PER_MILE = 1.609344
# Page cap when the fetch window is longer than 2 days (after the PC was off).
CATCH_UP_PAGES = 10

_CONTRACT_TYPES = {"permanent": ContractType.permanent, "contract": ContractType.contract}


class AdzunaCompany(BaseModel):
    display_name: str | None = None


class AdzunaLocation(BaseModel):
    display_name: str | None = None
    area: list[str] = Field(default_factory=list)


class AdzunaResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    title: str
    description: str = ""
    created: datetime
    redirect_url: str
    company: AdzunaCompany = Field(default_factory=AdzunaCompany)
    location: AdzunaLocation = Field(default_factory=AdzunaLocation)
    latitude: float | None = None
    longitude: float | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_is_predicted: str | int | None = None
    contract_type: str | None = None
    contract_time: str | None = None


class AdzunaPage(BaseModel):
    count: int = 0
    results: list[AdzunaResult] = Field(default_factory=list)


class AdzunaSource:
    name = "adzuna"

    def __init__(
        self,
        app_id: str,
        app_key: str,
        client: httpx.AsyncClient,
        *,
        max_pages: int = 5,
        page_size: int = MAX_PAGE_SIZE,
        min_request_interval: float = 2.5,
        max_attempts: int = 3,
        retry_wait: wait_base | None = None,
    ) -> None:
        if not 1 <= page_size <= MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be 1..{MAX_PAGE_SIZE}")
        self._credentials = {"app_id": app_id, "app_key": app_key}
        self._http = PoliteHttp(
            client,
            min_interval=min_request_interval,
            max_attempts=max_attempts,
            retry_wait=retry_wait,
        )
        self._max_pages = max_pages
        self._page_size = page_size

    async def fetch(
        self, query: SearchQuery, since: datetime, known_ids: frozenset[str] = frozenset()
    ) -> list[RawJob]:
        # No per-job requests to save, so known_ids is unused: search results are complete.
        days = max(1, math.ceil((datetime.now(UTC) - since).total_seconds() / 86400))
        # Catching up after downtime: allow more pages so a multi-day gap isn't cut short.
        # 3 searches x 10 pages stays well inside 250 requests a day.
        max_pages = self._max_pages if days <= 2 else max(self._max_pages, CATCH_UP_PAGES)
        params: dict[str, str | int] = {
            **self._credentials,
            "what": query.keywords,
            "results_per_page": self._page_size,
            "sort_by": "date",
            "max_days_old": days,
            "content-type": "application/json",
        }
        if query.location:
            params["where"] = query.location
        if query.distance_miles is not None:
            params["distance"] = round(query.distance_miles * KM_PER_MILE)
        if query.min_salary is not None:
            params["salary_min"] = query.min_salary

        found: dict[str, AdzunaResult] = {}
        for page_number in range(1, max_pages + 1):
            page = AdzunaPage.model_validate(await self._get_page(page_number, params))
            for result in page.results:
                if result.created >= since:
                    found.setdefault(result.id, result)
            reached_old = any(result.created < since for result in page.results)
            if (
                reached_old
                or len(page.results) < self._page_size
                or page_number * self._page_size >= page.count
            ):
                break
        return [self._to_raw_job(result) for result in found.values()]

    async def _get_page(self, page_number: int, params: dict[str, str | int]) -> object:
        try:
            return await self._http.get_json(f"{BASE_URL}/{page_number}", params=params)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            raise SourceError(f"Adzuna returned HTTP {status} for page {page_number}") from None
        except httpx.TransportError as exc:
            raise SourceError(f"Adzuna request failed: {type(exc).__name__}") from None

    def _to_raw_job(self, result: AdzunaResult) -> RawJob:
        predicted = str(result.salary_is_predicted) == "1"
        return RawJob(
            source=self.name,
            source_id=result.id,
            url=result.redirect_url,
            title=result.title,
            company_name=result.company.display_name or "Unknown",
            location_raw=result.location.display_name,
            latitude=result.latitude,
            longitude=result.longitude,
            salary_min=None if predicted else result.salary_min,
            salary_max=None if predicted else result.salary_max,
            salary_currency=None if predicted or result.salary_min is None else "GBP",
            contract_type=_CONTRACT_TYPES.get(result.contract_type or "", ContractType.unknown),
            description=result.description,
            posted_at=result.created,
            payload=result.model_dump(mode="json"),
        )
