"""Reed.co.uk Jobseeker API adapter.

Docs: https://www.reed.co.uk/developers/jobseeker
- Auth: HTTP Basic, API key as username, empty password.
- GET /search: keywords, locationName, distanceFromLocation, minimumSalary,
  resultsToTake (max 100), resultsToSkip. No date filter, so `since` is applied client-side.
- GET /jobs/{id}: full description, salaryType, contractType.
- Rate limits: none documented. We throttle to one request per `min_request_interval`
  seconds and back off on 429/5xx.

The docs list fields but not JSON names or date formats. Field names and the dd/mm/yyyy
date format come from observed responses. Check them against a real response once a key is set.
"""

import asyncio
import logging
import time
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential
from tenacity.wait import wait_base

from jobfinder.models.enums import ContractType, SalaryPeriod
from jobfinder.sources.base import RawJob, SearchQuery

logger = logging.getLogger(__name__)

BASE_URL = "https://www.reed.co.uk/api/1.0"
MAX_PAGE_SIZE = 100

_SALARY_PERIODS = {
    "per annum": SalaryPeriod.annual,
    "per day": SalaryPeriod.daily,
    "per hour": SalaryPeriod.hourly,
}
_CONTRACT_TYPES = {
    "permanent": ContractType.permanent,
    "contract": ContractType.contract,
    "temporary": ContractType.temporary,
}


class _ReedModel(BaseModel):
    # extra="allow" keeps unknown fields so the stored payload is complete.
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow")


class ReedSearchResult(_ReedModel):
    job_id: int
    employer_name: str
    job_title: str
    location_name: str | None = None
    minimum_salary: float | None = None
    maximum_salary: float | None = None
    currency: str | None = None
    date: str | None = None
    job_description: str = ""
    job_url: str


class ReedSearchPage(_ReedModel):
    results: list[ReedSearchResult]
    total_results: int


class ReedJobDetails(_ReedModel):
    job_id: int
    employer_name: str
    job_title: str
    location_name: str | None = None
    minimum_salary: float | None = None
    maximum_salary: float | None = None
    currency: str | None = None
    salary_type: str | None = None
    contract_type: str | None = None
    date_posted: str | None = None
    job_description: str = ""
    job_url: str
    external_url: str | None = None


def parse_reed_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%d/%m/%Y").replace(tzinfo=UTC)
    except ValueError:
        logger.warning("unparseable Reed date %r", value)
        return None


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status == 429 or status >= 500
    return isinstance(exc, httpx.TransportError)


class ReedSource:
    name = "reed"

    def __init__(
        self,
        api_key: str,
        client: httpx.AsyncClient,
        *,
        max_results: int = 500,
        page_size: int = MAX_PAGE_SIZE,
        fetch_details: bool = True,
        min_request_interval: float = 0.5,
        max_attempts: int = 4,
        retry_wait: wait_base | None = None,
    ) -> None:
        if not 1 <= page_size <= MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be 1..{MAX_PAGE_SIZE}")
        self._auth = httpx.BasicAuth(api_key, "")
        self._client = client
        self._max_results = max_results
        self._page_size = page_size
        self._fetch_details = fetch_details
        self._min_interval = min_request_interval
        self._max_attempts = max_attempts
        self._retry_wait = retry_wait or wait_exponential(multiplier=1, min=1, max=30)
        self._last_request = 0.0

    async def fetch(self, query: SearchQuery, since: datetime) -> list[RawJob]:
        results = await self._search(query, since.astimezone(UTC).date())
        jobs: list[RawJob] = []
        for result in results:
            details = await self._details(result.job_id) if self._fetch_details else None
            jobs.append(self._to_raw_job(result, details))
        return jobs

    async def _search(self, query: SearchQuery, since: date) -> list[ReedSearchResult]:
        params: dict[str, str | int] = {"keywords": query.keywords}
        if query.location:
            params["locationName"] = query.location
        if query.distance_miles is not None:
            params["distanceFromLocation"] = query.distance_miles
        if query.min_salary is not None:
            params["minimumSalary"] = query.min_salary

        # Keyed by job id: results can shift between pages while paginating.
        found: dict[int, ReedSearchResult] = {}
        skip = 0
        while skip < self._max_results:
            page_params = {**params, "resultsToTake": self._page_size, "resultsToSkip": skip}
            page = ReedSearchPage.model_validate(await self._get("/search", page_params))
            for result in page.results:
                posted = parse_reed_date(result.date)
                if posted is None or posted.date() >= since:
                    found.setdefault(result.job_id, result)
            skip += len(page.results)
            if len(page.results) < self._page_size or skip >= page.total_results:
                break
        return list(found.values())

    async def _details(self, job_id: int) -> ReedJobDetails | None:
        try:
            return ReedJobDetails.model_validate(await self._get(f"/jobs/{job_id}"))
        except httpx.HTTPError as exc:
            # Expired or unavailable listing: keep the search snippet instead.
            logger.warning("Reed details for job %s unavailable: %s", job_id, exc)
            return None

    async def _get(self, path: str, params: Mapping[str, str | int] | None = None) -> Any:
        retrying = AsyncRetrying(
            retry=retry_if_exception(_is_retryable),
            wait=self._retry_wait,
            stop=stop_after_attempt(self._max_attempts),
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:
                await self._throttle()
                response = await self._client.get(
                    f"{BASE_URL}{path}", params=params, auth=self._auth
                )
                response.raise_for_status()
                return response.json()
        raise AssertionError("unreachable: tenacity reraises on the final attempt")

    async def _throttle(self) -> None:
        delay = self._last_request + self._min_interval - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        self._last_request = time.monotonic()

    def _to_raw_job(self, result: ReedSearchResult, details: ReedJobDetails | None) -> RawJob:
        payload: dict[str, Any] = {"search": result.model_dump(by_alias=True)}
        if details is None:
            return RawJob(
                source=self.name,
                source_id=str(result.job_id),
                url=result.job_url,
                title=result.job_title,
                company_name=result.employer_name,
                location_raw=result.location_name,
                salary_min=result.minimum_salary,
                salary_max=result.maximum_salary,
                salary_currency=result.currency,
                description=result.job_description,
                posted_at=parse_reed_date(result.date),
                payload=payload,
            )

        payload["details"] = details.model_dump(by_alias=True)
        salary_type = (details.salary_type or "").strip().lower()
        contract_type = (details.contract_type or "").strip().lower()
        return RawJob(
            source=self.name,
            source_id=str(details.job_id),
            url=details.job_url,
            title=details.job_title,
            company_name=details.employer_name,
            location_raw=details.location_name,
            salary_min=details.minimum_salary,
            salary_max=details.maximum_salary,
            salary_period=_SALARY_PERIODS.get(salary_type, SalaryPeriod.unknown),
            salary_currency=details.currency,
            contract_type=_CONTRACT_TYPES.get(contract_type, ContractType.unknown),
            description=details.job_description or result.job_description,
            posted_at=parse_reed_date(details.date_posted) or parse_reed_date(result.date),
            payload=payload,
        )
