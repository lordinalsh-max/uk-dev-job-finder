"""Companies House public data API client, plus pure name matching and agency detection.

Docs: https://developer-specs.company-information.service.gov.uk/
- Base URL https://api.company-information.service.gov.uk. HTTP Basic auth with the API
  key as username and an empty password.
- GET /search/companies?q=&items_per_page=, GET /company/{number},
  GET /company/{number}/officers.
- Rate limit 600 requests per 5 minutes; exceeding it returns 429 for the rest of the
  window. We throttle to one request per 0.6 s, and a lookup costs up to 3 requests.
"""

import re
from dataclasses import dataclass
from datetime import date

import httpx
from pydantic import BaseModel, Field
from rapidfuzz import fuzz
from tenacity.wait import wait_base

from jobfinder.pipeline.normalise import company_key
from jobfinder.sources.http import PoliteHttp

BASE_URL = "https://api.company-information.service.gov.uk"
MATCH_THRESHOLD = 92.0

# SIC 2007 codes for recruitment: 78109 employment placement agencies, 78200 temporary
# employment, 78300 human resources provision. (78101 is theatrical casting, not recruitment.)
RECRUITMENT_SIC = {"78109", "78200", "78300"}
_RECRUITER_NAME = re.compile(
    r"\b(recruit\w*|resourcing|staffing|personnel|talent|headhunt\w*|executive search)\b", re.I
)

# Common SIC codes for employers of developers, for display.
SIC_DESCRIPTIONS = {
    "62011": "Ready-made interactive leisure and entertainment software development",
    "62012": "Business and domestic software development",
    "62020": "Information technology consultancy",
    "62030": "Computer facilities management",
    "62090": "Other information technology service activities",
    "63110": "Data processing, hosting and related activities",
    "63120": "Web portals",
    "58290": "Other software publishing",
    "64191": "Banks",
    "64999": "Financial intermediation not elsewhere classified",
    "66190": "Other activities auxiliary to financial services",
    "70229": "Management consultancy (other than financial)",
    "72190": "Other research and experimental development on natural sciences and engineering",
    "78101": "Motion picture, television and other theatrical casting",
    "78109": "Other activities of employment placement agencies",
    "78200": "Temporary employment agency activities",
    "78300": "Human resources provision and management of human resources functions",
    "84110": "General public administration activities",
    "85421": "First-degree level higher education",
    "86101": "Hospital activities",
}


class _SearchItem(BaseModel):
    title: str
    company_number: str
    company_status: str | None = None
    company_type: str | None = None
    date_of_creation: date | None = None


class _SearchPage(BaseModel):
    items: list[_SearchItem] = Field(default_factory=list)


class _Address(BaseModel):
    address_line_1: str | None = None
    address_line_2: str | None = None
    locality: str | None = None
    region: str | None = None
    postal_code: str | None = None

    def one_line(self) -> str | None:
        parts = [
            self.address_line_1,
            self.address_line_2,
            self.locality,
            self.region,
            self.postal_code,
        ]
        text = ", ".join(part.strip() for part in parts if part and part.strip())
        return text or None


class _Profile(BaseModel):
    company_name: str
    company_number: str
    company_status: str | None = None
    type: str | None = None
    date_of_creation: date | None = None
    sic_codes: list[str] = Field(default_factory=list)
    registered_office_address: _Address = Field(default_factory=_Address)


class _Officers(BaseModel):
    active_count: int | None = None


@dataclass(frozen=True)
class CompanyFacts:
    number: str
    name: str
    status: str | None
    company_type: str | None
    incorporated_on: date | None
    sic_codes: list[str]
    registered_address: str | None
    active_officers: int | None


def match_score(wanted: str, candidate: str) -> float:
    """Similarity of normalised names, ignoring suffixes like Ltd/Limited/UK/Group."""
    a, b = company_key(wanted), company_key(candidate)
    if not a or not b:
        return 0.0
    return float(fuzz.ratio(a, b))


def best_match(wanted: str, items: list[_SearchItem]) -> _SearchItem | None:
    """Best-scoring result above the threshold; active companies win ties."""
    scored = [(match_score(wanted, item.title), item) for item in items]
    good = [(score, item) for score, item in scored if score >= MATCH_THRESHOLD]
    if not good:
        return None
    return max(good, key=lambda pair: (pair[0], pair[1].company_status == "active"))[1]


def looks_like_recruiter(name: str, sic_codes: list[str]) -> bool:
    return bool(RECRUITMENT_SIC.intersection(sic_codes)) or bool(_RECRUITER_NAME.search(name))


class CompaniesHouseClient:
    def __init__(
        self,
        api_key: str,
        client: httpx.AsyncClient,
        *,
        min_request_interval: float = 0.6,
        max_attempts: int = 3,
        retry_wait: wait_base | None = None,
    ) -> None:
        self._auth = httpx.BasicAuth(api_key, "")
        self._http = PoliteHttp(
            client,
            min_interval=min_request_interval,
            max_attempts=max_attempts,
            retry_wait=retry_wait,
        )

    async def lookup(self, name: str) -> CompanyFacts | None:
        """Facts for the registered company best matching `name`, or None if no confident match.
        Raises httpx errors when the service fails, so callers can retry later."""
        page = _SearchPage.model_validate(
            await self._http.get_json(
                f"{BASE_URL}/search/companies",
                params={"q": name, "items_per_page": 10},
                auth=self._auth,
            )
        )
        match = best_match(name, page.items)
        if match is None:
            return None
        number = match.company_number
        profile = _Profile.model_validate(
            await self._http.get_json(f"{BASE_URL}/company/{number}", auth=self._auth)
        )
        try:
            officers = _Officers.model_validate(
                await self._http.get_json(
                    f"{BASE_URL}/company/{number}/officers",
                    params={"items_per_page": 1},
                    auth=self._auth,
                )
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
            officers = _Officers()
        return CompanyFacts(
            number=profile.company_number,
            name=profile.company_name,
            status=profile.company_status,
            company_type=profile.type,
            incorporated_on=profile.date_of_creation,
            sic_codes=profile.sic_codes,
            registered_address=profile.registered_office_address.one_line(),
            active_officers=officers.active_count,
        )
