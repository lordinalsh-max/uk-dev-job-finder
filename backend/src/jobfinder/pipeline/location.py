"""Geocoding UK locations via postcodes.io (free, no key), cached in the GeoCache table.

Endpoints: /postcodes/{postcode}, /outcodes/{outcode} and /places?q= (OS Open Names).
Rate limits aren't published; we throttle lightly and cache hits and misses forever.
"""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field
from sqlmodel import Session
from tenacity.wait import wait_base

from jobfinder.core.geo import distance_miles
from jobfinder.models import GeoCache
from jobfinder.pipeline.normalise import OUTCODE, POSTCODE
from jobfinder.sources.http import PoliteHttp

logger = logging.getLogger(__name__)

BASE_URL = "https://api.postcodes.io"

# Prefer bigger settlements when a name is ambiguous ("Richmond", "Newport").
_PLACE_RANK = {
    "Capital City": 0,
    "City": 1,
    "Town": 2,
    "Suburban Area": 3,
    "Village": 4,
    "Hamlet": 5,
    "Other Settlement": 6,
}


@dataclass(frozen=True)
class Place:
    name: str
    region: str | None
    latitude: float
    longitude: float


class Geocoder(Protocol):
    async def lookup(self, query: str) -> Place | None: ...


class _PostcodeResult(BaseModel):
    admin_district: str | None = None
    region: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class _OutcodeResult(BaseModel):
    admin_district: list[str] = Field(default_factory=list)
    latitude: float | None = None
    longitude: float | None = None


class _PlaceResult(BaseModel):
    name_1: str
    local_type: str | None = None
    region: str | None = None
    latitude: float | None = None
    longitude: float | None = None


NEAR_MILES = 60


def best_place(
    query: str, places: list[_PlaceResult], near: Sequence[tuple[float, float]] = ()
) -> _PlaceResult | None:
    """Exact name match first. Then, when `near` is given, places within NEAR_MILES of one of
    those points ('Richmond' for someone in London), then the biggest settlement."""
    wanted = query.casefold()
    # /places is fuzzy full-text search: "USA" returns "Usan". Accept only names containing
    # the query as whole words ("Newcastle" -> "Newcastle upon Tyne",
    # "Wootton Bassett" -> "Royal Wootton Bassett").
    contains_query = re.compile(rf"(?<!\w){re.escape(wanted)}(?!\w)")
    candidates = [
        p
        for p in places
        if p.latitude is not None
        and p.longitude is not None
        and contains_query.search(p.name_1.casefold())
    ]
    if not candidates:
        return None

    def far(place: _PlaceResult) -> bool:
        assert place.latitude is not None
        assert place.longitude is not None
        return bool(near) and all(
            distance_miles(place.latitude, place.longitude, lat, lon) > NEAR_MILES
            for lat, lon in near
        )

    return min(
        candidates,
        key=lambda p: (
            p.name_1.casefold() != wanted,
            far(p),
            _PLACE_RANK.get(p.local_type or "", 99),
        ),
    )


class PostcodesIoGeocoder:
    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        near: Sequence[tuple[float, float]] = (),
        min_request_interval: float = 0.1,
        max_attempts: int = 3,
        retry_wait: wait_base | None = None,
    ) -> None:
        self._near = tuple(near)
        self._http = PoliteHttp(
            client,
            min_interval=min_request_interval,
            max_attempts=max_attempts,
            retry_wait=retry_wait,
        )

    async def lookup(self, query: str) -> Place | None:
        """Return None when nothing matches. Raises httpx errors when the service fails."""
        text = query.strip()
        if POSTCODE.fullmatch(text):
            data = await self._get(f"/postcodes/{quote(text)}")
            if data is None:
                return None
            postcode = _PostcodeResult.model_validate(data)
            if postcode.latitude is None or postcode.longitude is None:
                return None
            return Place(
                postcode.admin_district or text.upper(),
                postcode.region,
                postcode.latitude,
                postcode.longitude,
            )
        if OUTCODE.fullmatch(text):
            data = await self._get(f"/outcodes/{quote(text)}")
            if data is None:
                return None
            outcode = _OutcodeResult.model_validate(data)
            if outcode.latitude is None or outcode.longitude is None:
                return None
            name = outcode.admin_district[0] if outcode.admin_district else text.upper()
            return Place(name, None, outcode.latitude, outcode.longitude)

        data = await self._get("/places", {"q": text, "limit": 20})
        places = [_PlaceResult.model_validate(p) for p in data or []]
        place = best_place(text, places, self._near)
        if place is None or place.latitude is None or place.longitude is None:
            return None
        return Place(place.name_1, place.region, place.latitude, place.longitude)

    async def _get(self, path: str, params: dict[str, str | int] | None = None) -> Any:
        try:
            body = await self._http.get_json(f"{BASE_URL}{path}", params=params)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        return body.get("result") if isinstance(body, dict) else None


class CachedGeocoder:
    """Caches results (including misses) in GeoCache. Service errors return None, uncached."""

    def __init__(self, session: Session, inner: Geocoder) -> None:
        self._session = session
        self._inner = inner

    async def lookup(self, query: str) -> Place | None:
        key = " ".join(query.lower().split())
        cached = self._session.get(GeoCache, key)
        if cached is not None:
            if not cached.found:
                return None
            assert cached.name is not None
            assert cached.latitude is not None
            assert cached.longitude is not None
            return Place(cached.name, cached.region, cached.latitude, cached.longitude)

        try:
            place = await self._inner.lookup(query)
        except httpx.HTTPError as exc:
            logger.warning("geocoding %r failed: %s", query, exc)
            return None

        self._session.add(
            GeoCache(
                query=key,
                found=place is not None,
                name=place.name if place else None,
                region=place.region if place else None,
                latitude=place.latitude if place else None,
                longitude=place.longitude if place else None,
                fetched_at=datetime.now(UTC),
            )
        )
        self._session.flush()
        return place
