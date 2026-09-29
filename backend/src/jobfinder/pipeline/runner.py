"""Run several sources through the pipeline, then rescore. Shared by the CLI, API and scheduler."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta

import httpx
from sqlmodel import Session

from jobfinder import __version__
from jobfinder.core.config import Settings
from jobfinder.models import IngestStatus
from jobfinder.pipeline.ingest import default_since, run_ingest, utcnow
from jobfinder.pipeline.location import CachedGeocoder, PostcodesIoGeocoder
from jobfinder.scoring.apply import RescoreResult, rescore_jobs
from jobfinder.scoring.preferences import load_preferences
from jobfinder.sources.base import SearchQuery
from jobfinder.sources.registry import SourceNotConfiguredError, build_source

logger = logging.getLogger(__name__)

USER_AGENT = f"jobfinder/{__version__} (personal job search)"

# One ingest at a time per process: runs share the SQLite DB and the sources' rate limits.
ingest_lock = asyncio.Lock()


@dataclass(frozen=True)
class SourceOutcome:
    source: str
    run_id: int | None  # None when skipped
    status: IngestStatus | None
    fetched: int = 0
    new: int = 0
    merged: int = 0
    updated: int = 0
    error: str | None = None


@dataclass(frozen=True)
class IngestSummary:
    outcomes: list[SourceOutcome]
    rescore: RescoreResult | None


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT})


async def ingest_sources(
    session: Session,
    client: httpx.AsyncClient,
    settings: Settings,
    names: list[str],
    query: SearchQuery,
    *,
    trigger: str,
    since_days: int | None = None,
) -> IngestSummary:
    """Ingest each named source (skipping ones without credentials), then rescore all jobs."""
    prefs = load_preferences(session)
    near = [
        (loc.latitude, loc.longitude)
        for loc in prefs.locations
        if loc.latitude is not None and loc.longitude is not None
    ]
    geocoder = CachedGeocoder(session, PostcodesIoGeocoder(client, near=near))
    outcomes: list[SourceOutcome] = []
    for name in names:
        try:
            source = build_source(name, settings, client)
        except SourceNotConfiguredError as exc:
            outcomes.append(SourceOutcome(source=name, run_id=None, status=None, error=str(exc)))
            continue
        now = utcnow()
        since = (
            now - timedelta(days=since_days)
            if since_days is not None
            else default_since(session, name, now)
        )
        run = await run_ingest(session, source, query, since, geocoder=geocoder, trigger=trigger)
        outcomes.append(
            SourceOutcome(
                source=run.source,
                run_id=run.id,
                status=run.status,
                fetched=run.fetched,
                new=run.new,
                merged=run.merged,
                updated=run.updated,
                error=run.error_message,
            )
        )

    ran = any(outcome.run_id is not None for outcome in outcomes)
    rescore = rescore_jobs(session, prefs, utcnow()) if ran else None
    return IngestSummary(outcomes=outcomes, rescore=rescore)
