import html
from dataclasses import dataclass

from jobfinder.models.enums import RemotePolicy
from jobfinder.pipeline.location import Geocoder, Place
from jobfinder.pipeline.normalise import (
    Salary,
    broaden_location,
    clean_location,
    company_key,
    dedupe_hash,
    detect_remote_policy,
    html_to_text,
    resolve_salary,
    title_key,
)
from jobfinder.sources.base import RawJob


@dataclass(frozen=True)
class NormalisedJob:
    raw: RawJob
    title: str
    title_key: str
    company_name: str
    company_key: str
    description: str
    remote_policy: RemotePolicy
    location_normalised: str | None
    region: str | None
    latitude: float | None
    longitude: float | None
    salary: Salary
    dedupe_hash: str


async def geocode(raw_location: str | None, geocoder: Geocoder) -> tuple[str | None, Place | None]:
    """Return (the place name we'd display, the geocoded place if found)."""
    query = clean_location(raw_location)
    if query is None:
        return None, None
    place = await geocoder.lookup(query)
    if place is None:
        broader = broaden_location(query)
        if broader is not None:
            place = await geocoder.lookup(broader)
    return (place.name if place else query), place


async def normalise_job(raw: RawJob, geocoder: Geocoder) -> NormalisedJob:
    title = " ".join(html_to_text(raw.title).split())
    company = " ".join(html.unescape(raw.company_name).split())
    description = html_to_text(raw.description)
    location, place = await geocode(raw.location_raw, geocoder)
    return NormalisedJob(
        raw=raw,
        title=title,
        title_key=title_key(title),
        company_name=company,
        company_key=company_key(company),
        description=description,
        remote_policy=detect_remote_policy(title, raw.location_raw, description),
        location_normalised=location,
        region=place.region if place else None,
        latitude=place.latitude if place else raw.latitude,
        longitude=place.longitude if place else raw.longitude,
        salary=resolve_salary(
            raw.salary_min, raw.salary_max, raw.salary_period, f"{title}\n{description}"
        ),
        dedupe_hash=dedupe_hash(title, company, location),
    )
