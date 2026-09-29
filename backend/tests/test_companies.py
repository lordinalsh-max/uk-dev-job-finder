from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx
from sqlmodel import Session, select
from tenacity import wait_none

from jobfinder.enrichment.companies import apply_facts, ensure_companies, lookup_companies
from jobfinder.enrichment.companies_house import (
    BASE_URL,
    CompaniesHouseClient,
    CompanyFacts,
    _SearchItem,
    best_match,
    looks_like_recruiter,
    match_score,
)
from jobfinder.models import Company, Job

NOW = datetime(2026, 9, 29, 12, 0, tzinfo=UTC)


def _item(title: str, number: str = "01234567", status: str = "active") -> _SearchItem:
    return _SearchItem(title=title, company_number=number, company_status=status)


@pytest.mark.parametrize(
    ("wanted", "candidate", "matches"),
    [
        ("Acme Fintech Ltd", "ACME FINTECH LIMITED", True),
        ("Acme Fintech", "ACME FINTECH (UK) LTD", True),
        ("Acme Fintech", "ACME FINTECH HOLDINGS GROUP PLC", True),
        ("Acme Fintech", "ACME FOODS LIMITED", False),
        ("Noir", "NOIR CONSULTING LIMITED", False),  # too different: don't guess
        ("", "ANYTHING LTD", False),
    ],
)
def test_match_score(wanted: str, candidate: str, matches: bool) -> None:
    assert (match_score(wanted, candidate) >= 92) is matches


def test_best_match_prefers_active_company() -> None:
    items = [
        _item("ACME FINTECH LIMITED", "111", status="dissolved"),
        _item("ACME FINTECH LTD", "222", status="active"),
        _item("ACME FOODS LTD", "333"),
    ]
    match = best_match("Acme Fintech", items)
    assert match is not None
    assert match.company_number == "222"
    assert best_match("Globex", items) is None


@pytest.mark.parametrize(
    ("name", "sic", "recruiter"),
    [
        ("Noir", ["78109"], True),
        ("Sanderson Recruitment", [], True),
        ("Be-IT Resourcing", [], True),
        ("Acme Fintech", ["62012"], False),
        ("Casting Co", ["78101"], False),  # theatrical casting, not recruitment
    ],
)
def test_looks_like_recruiter(name: str, sic: list[str], recruiter: bool) -> None:
    assert looks_like_recruiter(name, sic) is recruiter


# --- API client ---------------------------------------------------------------------------


SEARCH = {
    "items": [
        {"title": "ACME FOODS LIMITED", "company_number": "09999999", "company_status": "active"},
        {
            "title": "ACME FINTECH LIMITED",
            "company_number": "12345678",
            "company_status": "active",
            "company_type": "ltd",
            "date_of_creation": "2019-03-14",
        },
    ]
}
PROFILE = {
    "company_name": "ACME FINTECH LIMITED",
    "company_number": "12345678",
    "company_status": "active",
    "type": "ltd",
    "date_of_creation": "2019-03-14",
    "sic_codes": ["62012", "62020"],
    "registered_office_address": {
        "address_line_1": "1 Example Street",
        "locality": "London",
        "postal_code": "EC2A 4BX",
    },
}


@pytest.fixture
async def ch() -> AsyncIterator[CompaniesHouseClient]:
    async with httpx.AsyncClient() as client:
        yield CompaniesHouseClient("ch-key", client, min_request_interval=0, retry_wait=wait_none())


@pytest.mark.anyio
@respx.mock
async def test_lookup_returns_facts(ch: CompaniesHouseClient) -> None:
    search = respx.get(f"{BASE_URL}/search/companies").respond(json=SEARCH)
    respx.get(f"{BASE_URL}/company/12345678").respond(json=PROFILE)
    respx.get(f"{BASE_URL}/company/12345678/officers").respond(json={"active_count": 4})

    facts = await ch.lookup("Acme Fintech Ltd")

    assert facts == CompanyFacts(
        number="12345678",
        name="ACME FINTECH LIMITED",
        status="active",
        company_type="ltd",
        incorporated_on=date(2019, 3, 14),
        sic_codes=["62012", "62020"],
        registered_address="1 Example Street, London, EC2A 4BX",
        active_officers=4,
    )
    request = search.calls[0].request
    assert request.url.params["q"] == "Acme Fintech Ltd"
    assert request.headers["Authorization"].startswith("Basic ")


@pytest.mark.anyio
@respx.mock
async def test_lookup_without_confident_match(ch: CompaniesHouseClient) -> None:
    respx.get(f"{BASE_URL}/search/companies").respond(json=SEARCH)
    assert await ch.lookup("Globex Corporation") is None


@pytest.mark.anyio
@respx.mock
async def test_missing_officers_is_not_fatal(ch: CompaniesHouseClient) -> None:
    respx.get(f"{BASE_URL}/search/companies").respond(json=SEARCH)
    respx.get(f"{BASE_URL}/company/12345678").respond(json=PROFILE)
    respx.get(f"{BASE_URL}/company/12345678/officers").respond(404)

    facts = await ch.lookup("Acme Fintech")

    assert facts is not None
    assert facts.active_officers is None


# --- Company rows ---------------------------------------------------------------------------


def _job(n: int, company: str, key: str, **fields: Any) -> Job:
    return Job(
        source="reed",
        source_id=str(n),
        url="u",
        title="Dev",
        company_name=company,
        company_key=key,
        first_seen_at=NOW,
        last_seen_at=NOW,
        **fields,
    )


def test_ensure_companies_creates_one_row_per_key_and_links_jobs(session: Session) -> None:
    session.add_all(
        [
            _job(1, "Acme Fintech Ltd", "acme fintech"),
            _job(2, "ACME FINTECH", "acme fintech"),
            _job(3, "Sanderson Recruitment", "sanderson recruitment"),
        ]
    )
    session.commit()

    assert ensure_companies(session) == 2
    assert ensure_companies(session) == 0  # idempotent

    companies = {c.key: c for c in session.exec(select(Company)).all()}
    assert companies["acme fintech"].name == "Acme Fintech Ltd"
    assert companies["sanderson recruitment"].is_recruiter  # from the name alone
    jobs = session.exec(select(Job)).all()
    assert {job.company_id for job in jobs[:2]} == {companies["acme fintech"].id}


class FakeCH:
    def __init__(self, results: dict[str, CompanyFacts | Exception | None]) -> None:
        self.results = results
        self.calls: list[str] = []

    async def lookup(self, name: str) -> CompanyFacts | None:
        self.calls.append(name)
        result = self.results.get(name)
        if isinstance(result, Exception):
            raise result
        return result


FACTS = CompanyFacts(
    "12345678", "ACME FINTECH LIMITED", "active", "ltd", date(2019, 3, 14), ["78109"], "London", 3
)


@pytest.mark.anyio
async def test_lookup_companies_applies_facts_and_statuses(session: Session) -> None:
    session.add_all(
        [
            Company(name="Acme", key="acme"),
            Company(name="Ghost", key="ghost"),
            Company(name="Flaky", key="flaky"),
        ]
    )
    session.commit()
    fake = FakeCH(
        {
            "Acme": FACTS,
            "Ghost": None,
            "Flaky": httpx.HTTPStatusError(
                "boom", request=httpx.Request("GET", "http://x"), response=httpx.Response(500)
            ),
        }
    )

    done = await lookup_companies(session, fake, NOW)  # type: ignore[arg-type]

    assert done == 2
    rows = {c.name: c for c in session.exec(select(Company)).all()}
    assert rows["Acme"].lookup_status == "matched"
    assert rows["Acme"].companies_house_number == "12345678"
    assert rows["Acme"].is_recruiter  # SIC 78109
    assert rows["Ghost"].lookup_status == "not_found"
    assert rows["Flaky"].lookup_status == "error"

    # Nothing is due again straight away...
    fake.calls.clear()
    assert await lookup_companies(session, fake, NOW + timedelta(hours=1)) == 0  # type: ignore[arg-type]
    assert fake.calls == []
    # ...errors retry after a day, matches refresh after 90 days.
    await lookup_companies(session, fake, NOW + timedelta(days=2))  # type: ignore[arg-type]
    assert fake.calls == ["Flaky"]


@pytest.mark.anyio
async def test_rate_limit_stops_the_run(session: Session) -> None:
    session.add_all([Company(name="A", key="a"), Company(name="B", key="b")])
    session.commit()
    limited = httpx.HTTPStatusError(
        "429", request=httpx.Request("GET", "http://x"), response=httpx.Response(429)
    )
    fake = FakeCH({"A": limited, "B": FACTS})

    await lookup_companies(session, fake, NOW)  # type: ignore[arg-type]

    assert fake.calls == ["A"]


def test_apply_facts_not_found() -> None:
    company = Company(name="Ghost", key="ghost")
    apply_facts(company, None, NOW)
    assert (company.lookup_status, company.looked_up_at) == ("not_found", NOW)
