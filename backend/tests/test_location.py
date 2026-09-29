from collections.abc import AsyncIterator

import httpx
import pytest
import respx
from sqlmodel import Session, select
from tenacity import wait_none

from jobfinder.models import GeoCache
from jobfinder.pipeline.location import BASE_URL, CachedGeocoder, Place, PostcodesIoGeocoder
from tests.conftest import load_fixture

pytestmark = pytest.mark.anyio


@pytest.fixture
async def geocoder() -> AsyncIterator[PostcodesIoGeocoder]:
    async with httpx.AsyncClient() as client:
        yield PostcodesIoGeocoder(client, min_request_interval=0, retry_wait=wait_none())


@respx.mock
async def test_place_prefers_exact_name_and_bigger_settlement(
    geocoder: PostcodesIoGeocoder,
) -> None:
    route = respx.get(f"{BASE_URL}/places").respond(
        json=load_fixture("postcodes/places_london.json")
    )

    place = await geocoder.lookup("London")

    assert place == Place("London", "London", 51.50732, -0.12765)
    assert route.calls[0].request.url.params["q"] == "London"


@respx.mock
async def test_postcode_lookup(geocoder: PostcodesIoGeocoder) -> None:
    respx.get(f"{BASE_URL}/postcodes/EC2A%204BX").respond(
        json=load_fixture("postcodes/postcode_ec2a4bx.json")
    )

    assert await geocoder.lookup("EC2A 4BX") == Place("Hackney", "London", 51.524792, -0.081455)


@respx.mock
async def test_outcode_lookup(geocoder: PostcodesIoGeocoder) -> None:
    respx.get(f"{BASE_URL}/outcodes/M1").respond(json=load_fixture("postcodes/outcode_m1.json"))

    assert await geocoder.lookup("M1") == Place("Manchester", None, 53.47761, -2.23328)


@respx.mock
async def test_unknown_place_and_invalid_postcode_return_none(
    geocoder: PostcodesIoGeocoder,
) -> None:
    respx.get(f"{BASE_URL}/places").respond(json=load_fixture("postcodes/places_empty.json"))
    respx.get(f"{BASE_URL}/postcodes/ZZ9%209ZZ").respond(
        404, json={"status": 404, "error": "Invalid postcode"}
    )

    assert await geocoder.lookup("Atlantis") is None
    assert await geocoder.lookup("ZZ9 9ZZ") is None


class CountingGeocoder:
    def __init__(self, result: Place | Exception | None) -> None:
        self.result = result
        self.calls = 0

    async def lookup(self, query: str) -> Place | None:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


async def test_cache_stores_hits_and_misses(session: Session) -> None:
    hit = CountingGeocoder(Place("Leeds", "Yorkshire and The Humber", 53.8, -1.55))
    cached = CachedGeocoder(session, hit)

    assert await cached.lookup("Leeds") == hit.result
    assert await cached.lookup("  LEEDS ") == hit.result
    assert hit.calls == 1

    miss = CountingGeocoder(None)
    cached_miss = CachedGeocoder(session, miss)
    assert await cached_miss.lookup("Atlantis") is None
    assert await cached_miss.lookup("atlantis") is None
    assert miss.calls == 1


async def test_cache_does_not_store_service_errors(session: Session) -> None:
    failing = CountingGeocoder(httpx.ConnectError("down"))
    cached = CachedGeocoder(session, failing)

    assert await cached.lookup("Leeds") is None
    assert await cached.lookup("Leeds") is None
    assert failing.calls == 2
    assert session.exec(select(GeoCache)).all() == []
