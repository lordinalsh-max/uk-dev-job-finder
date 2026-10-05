from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from tenacity import wait_none

from jobfinder.models import ContractType
from jobfinder.sources.adzuna import BASE_URL, CATCH_UP_PAGES, AdzunaSource
from jobfinder.sources.base import SearchQuery, SourceError
from tests.conftest import load_fixture

pytestmark = pytest.mark.anyio

SINCE = datetime(2026, 9, 22, tzinfo=UTC)
QUERY = SearchQuery(keywords="developer", location="London", distance_miles=10, min_salary=50_000)
SECRET = "super-secret-key"


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as http_client:
        yield http_client


def _source(client: httpx.AsyncClient, **kwargs: int) -> AdzunaSource:
    return AdzunaSource(
        "app-id",
        SECRET,
        client,
        page_size=2,
        min_request_interval=0,
        retry_wait=wait_none(),
        **kwargs,
    )


def _mock_pages(router: respx.MockRouter) -> tuple[respx.Route, respx.Route]:
    page1 = router.get(f"{BASE_URL}/1").respond(json=load_fixture("adzuna/search_page1.json"))
    page2 = router.get(f"{BASE_URL}/2").respond(json=load_fixture("adzuna/search_page2.json"))
    return page1, page2


@respx.mock
async def test_fetch_maps_results_and_stops_at_old_listings(client: httpx.AsyncClient) -> None:
    page1, page2 = _mock_pages(respx.mock)

    jobs = await _source(client).fetch(QUERY, SINCE)

    assert page1.call_count == 1
    assert page2.call_count == 1
    assert [job.source_id for job in jobs] == ["4901234567", "4901234999"]

    python, go = jobs
    assert python.source == "adzuna"
    assert python.title == "Senior <strong>Python</strong> Developer (Hybrid)"  # cleaned later
    assert python.company_name == "Acme Fintech"
    assert python.location_raw == "London, UK"
    assert (python.latitude, python.longitude) == (51.5074, -0.1278)
    assert (python.salary_min, python.salary_max, python.salary_currency) == (75000, 90000, "GBP")
    assert python.contract_type is ContractType.permanent
    assert python.posted_at == datetime(2026, 9, 28, 7, 15, tzinfo=UTC)
    assert python.url.startswith("https://www.adzuna.co.uk/jobs/land/ad/4901234567")

    # Adzuna's predicted salaries are estimates. Drop them but keep them in the payload.
    assert (go.salary_min, go.salary_max, go.salary_currency) == (None, None, None)
    assert go.payload["salary_is_predicted"] == "1"
    assert go.contract_type is ContractType.unknown


@respx.mock
async def test_sends_credentials_and_query_params(client: httpx.AsyncClient) -> None:
    page1, _ = _mock_pages(respx.mock)

    await _source(client).fetch(QUERY, SINCE)

    params = page1.calls[0].request.url.params
    assert params["app_id"] == "app-id"
    assert params["app_key"] == SECRET
    assert params["what"] == "developer"
    assert params["where"] == "London"
    assert params["distance"] == "16"  # km
    assert params["salary_min"] == "50000"
    assert params["sort_by"] == "date"
    assert params["results_per_page"] == "2"
    assert int(params["max_days_old"]) >= 7


@respx.mock
async def test_respects_max_pages(client: httpx.AsyncClient) -> None:
    page1, page2 = _mock_pages(respx.mock)

    await _source(client, max_pages=1).fetch(QUERY, datetime.now(UTC) - timedelta(days=1))

    assert (page1.call_count, page2.call_count) == (1, 0)


@respx.mock
async def test_http_errors_do_not_leak_the_api_key(client: httpx.AsyncClient) -> None:
    respx.get(f"{BASE_URL}/1").respond(401)

    with pytest.raises(SourceError) as excinfo:
        await _source(client).fetch(QUERY, SINCE)

    assert str(excinfo.value) == "Adzuna returned HTTP 401 for page 1"
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__


@respx.mock
async def test_retries_then_succeeds(client: httpx.AsyncClient) -> None:
    route = respx.get(f"{BASE_URL}/1").mock(
        side_effect=[
            httpx.Response(429),
            httpx.Response(200, json=load_fixture("adzuna/search_page1.json")),
        ]
    )
    respx.get(f"{BASE_URL}/2").respond(json=load_fixture("adzuna/search_page2.json"))

    jobs = await _source(client).fetch(QUERY, SINCE)

    assert route.call_count == 2
    assert len(jobs) == 2


def _fresh_page(request: httpx.Request) -> httpx.Response:
    """Every page full of jobs posted an hour ago, out of many: paging only stops at the cap."""
    page = load_fixture("adzuna/search_page1.json")
    number = request.url.path.rsplit("/", 1)[-1]
    created = (datetime.now(UTC) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for index, result in enumerate(page["results"]):
        result["id"] = f"{number}-{index}"
        result["created"] = created
    page["count"] = 10_000
    return httpx.Response(200, json=page)


# A normal twice-daily window is ~1.5 days (12h since the last success plus 1 day overlap).
@pytest.mark.parametrize(
    ("days", "pages"), [(1, 3), (1.5, 3), (2.5, CATCH_UP_PAGES), (5, CATCH_UP_PAGES)]
)
@respx.mock
async def test_catch_up_windows_get_more_pages(
    client: httpx.AsyncClient, days: float, pages: int
) -> None:
    route = respx.get(url__startswith=BASE_URL).mock(side_effect=_fresh_page)

    await _source(client, max_pages=3).fetch(QUERY, datetime.now(UTC) - timedelta(days=days))

    assert route.call_count == pages
