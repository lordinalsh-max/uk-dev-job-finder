import base64
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
import respx
from tenacity import wait_none

from jobfinder.models import ContractType, SalaryPeriod
from jobfinder.sources.base import SearchQuery
from jobfinder.sources.reed import BASE_URL, ReedSource, parse_reed_date
from tests.conftest import load_fixture

pytestmark = pytest.mark.anyio

SEARCH_URL = f"{BASE_URL}/search"
SINCE = datetime(2026, 9, 22, tzinfo=UTC)
QUERY = SearchQuery(keywords="python developer", location="London", distance_miles=20)


def _search_by_skip(request: httpx.Request) -> httpx.Response:
    page = "search_page1" if request.url.params["resultsToSkip"] == "0" else "search_page2"
    return httpx.Response(200, json=load_fixture(f"reed/{page}.json"))


def _mock_details(router: respx.MockRouter) -> None:
    for job_id in (55001234, 55001235):
        router.get(f"{BASE_URL}/jobs/{job_id}").respond(
            json=load_fixture(f"reed/job_{job_id}.json")
        )


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as http_client:
        yield http_client


def _source(client: httpx.AsyncClient, **kwargs: object) -> ReedSource:
    defaults: dict[str, object] = {
        "page_size": 2,
        "min_request_interval": 0,
        "retry_wait": wait_none(),
    }
    return ReedSource("test-key", client, **{**defaults, **kwargs})  # type: ignore[arg-type]


@respx.mock
async def test_fetch_paginates_filters_by_since_and_uses_details(
    client: httpx.AsyncClient,
) -> None:
    search = respx.get(SEARCH_URL).mock(side_effect=_search_by_skip)
    _mock_details(respx.mock)

    jobs = await _source(client).fetch(QUERY, SINCE)

    assert search.call_count == 2
    # 55001236 was posted 01/08/2026, before SINCE, so it is skipped without a details call.
    assert [job.source_id for job in jobs] == ["55001234", "55001235"]

    perm, contract = jobs
    assert perm.source == "reed"
    assert perm.title == "Senior Python Developer"
    assert perm.company_name == "Acme Fintech Ltd"
    assert perm.location_raw == "London"
    assert (perm.salary_min, perm.salary_max) == (75000.0, 90000.0)
    assert perm.salary_period is SalaryPeriod.annual
    assert perm.contract_type is ContractType.permanent
    assert perm.description.startswith("<p>Senior Python Developer")
    assert perm.posted_at == datetime(2026, 9, 27, tzinfo=UTC)
    assert perm.url == "https://www.reed.co.uk/jobs/senior-python-developer/55001234"
    assert set(perm.payload) == {"search", "details"}
    assert perm.payload["details"]["salary"] == "£75,000 - £90,000 per annum"

    assert contract.salary_period is SalaryPeriod.daily
    assert (contract.salary_min, contract.salary_max) == (500.0, 600.0)
    assert contract.contract_type is ContractType.contract


@respx.mock
async def test_sends_query_params_and_basic_auth(client: httpx.AsyncClient) -> None:
    search = respx.get(SEARCH_URL).mock(side_effect=_search_by_skip)
    _mock_details(respx.mock)

    await _source(client).fetch(QUERY, SINCE)

    first = search.calls[0].request
    assert dict(first.url.params) == {
        "keywords": "python developer",
        "locationName": "London",
        "distanceFromLocation": "20",
        "resultsToTake": "2",
        "resultsToSkip": "0",
    }
    expected = base64.b64encode(b"test-key:").decode()
    assert first.headers["Authorization"] == f"Basic {expected}"


@respx.mock
async def test_falls_back_to_search_result_when_details_missing(
    client: httpx.AsyncClient,
) -> None:
    respx.get(SEARCH_URL).mock(side_effect=_search_by_skip)
    respx.get(f"{BASE_URL}/jobs/55001234").respond(404)
    respx.get(f"{BASE_URL}/jobs/55001235").respond(json=load_fixture("reed/job_55001235.json"))

    jobs = await _source(client).fetch(QUERY, SINCE)

    fallback = jobs[0]
    assert fallback.source_id == "55001234"
    assert fallback.description.startswith("Senior Python Developer needed")
    assert fallback.salary_period is SalaryPeriod.unknown
    assert fallback.posted_at == datetime(2026, 9, 27, tzinfo=UTC)
    assert set(fallback.payload) == {"search"}


@respx.mock
async def test_skips_details_when_disabled(client: httpx.AsyncClient) -> None:
    respx.get(SEARCH_URL).mock(side_effect=_search_by_skip)

    jobs = await _source(client, fetch_details=False).fetch(QUERY, SINCE)

    assert len(jobs) == 2  # no details routes mocked: respx would fail on any details call


@respx.mock
async def test_retries_rate_limit_and_server_errors(client: httpx.AsyncClient) -> None:
    search = respx.get(SEARCH_URL).mock(
        side_effect=[
            httpx.Response(429),
            httpx.Response(503),
            httpx.Response(200, json=load_fixture("reed/search_page1.json")),
            httpx.Response(200, json=load_fixture("reed/search_page2.json")),
        ]
    )
    _mock_details(respx.mock)

    jobs = await _source(client).fetch(QUERY, SINCE)

    assert search.call_count == 4
    assert len(jobs) == 2


@respx.mock
async def test_gives_up_after_max_attempts(client: httpx.AsyncClient) -> None:
    search = respx.get(SEARCH_URL).respond(503)

    with pytest.raises(httpx.HTTPStatusError):
        await _source(client, max_attempts=3).fetch(QUERY, SINCE)

    assert search.call_count == 3


@respx.mock
async def test_does_not_retry_client_errors(client: httpx.AsyncClient) -> None:
    search = respx.get(SEARCH_URL).respond(401)

    with pytest.raises(httpx.HTTPStatusError):
        await _source(client).fetch(QUERY, SINCE)

    assert search.call_count == 1


@respx.mock
async def test_stops_at_max_results(client: httpx.AsyncClient) -> None:
    search = respx.get(SEARCH_URL).mock(side_effect=_search_by_skip)
    _mock_details(respx.mock)

    await _source(client, max_results=2).fetch(QUERY, SINCE)

    assert search.call_count == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("27/09/2026", datetime(2026, 9, 27, tzinfo=UTC)),
        ("2026-09-27", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_reed_date(value: str | None, expected: datetime | None) -> None:
    assert parse_reed_date(value) == expected


@respx.mock
async def test_known_jobs_skip_the_details_request(client: httpx.AsyncClient) -> None:
    respx.get(SEARCH_URL).mock(side_effect=_search_by_skip)
    details = respx.get(f"{BASE_URL}/jobs/55001235").respond(
        json=load_fixture("reed/job_55001235.json")
    )

    jobs = await _source(client).fetch(QUERY, SINCE, known_ids=frozenset({"55001234"}))

    known, fresh = jobs
    assert known.partial is True
    assert known.description.startswith("Senior Python Developer needed")  # search snippet
    assert fresh.partial is False
    assert details.call_count == 1  # no request for 55001234
