"""Run saved searches against sources, then rescore. Shared by the CLI, API and scheduler."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from sqlmodel import Session, col, select

from jobfinder import __version__
from jobfinder.core.config import Settings
from jobfinder.core.locks import FileLock, lock_path
from jobfinder.enrichment.run import EnrichSummary, enrich_all
from jobfinder.models import IngestRun, IngestStatus
from jobfinder.pipeline.ingest import default_since, run_ingest, utcnow
from jobfinder.pipeline.location import CachedGeocoder, PostcodesIoGeocoder
from jobfinder.scoring.apply import RescoreResult, rescore_jobs
from jobfinder.scoring.preferences import SavedSearch, load_preferences
from jobfinder.sources.base import SearchQuery
from jobfinder.sources.registry import SourceNotConfiguredError, build_source

logger = logging.getLogger(__name__)

USER_AGENT = f"jobfinder/{__version__} (personal job search)"
MAX_BACKOFF = timedelta(hours=24)
# Window key for sources whose content isn't driven by our searches (alert emails).
ALERTS_SEARCH = SavedSearch(name="alerts", keywords="alerts")

# One ingest at a time: runs share the SQLite DB and the sources' rate limits. The asyncio
# lock covers this process; the file lock covers other processes on the same database
# (the always-on server, a dev server, the CLI).
ingest_lock = asyncio.Lock()


def _ingest_file_lock(settings: Settings) -> FileLock:
    return FileLock(lock_path(settings.database_url, "ingest"))


async def acquire_ingest(settings: Settings) -> FileLock | None:
    """Take both ingest locks, or neither. Returns the file lock to pass to release_ingest,
    or None if an ingest is already running here or in another process."""
    if ingest_lock.locked():
        return None
    file_lock = _ingest_file_lock(settings)
    if not file_lock.acquire():
        return None
    await ingest_lock.acquire()  # uncontended, so it completes without yielding
    return file_lock


def release_ingest(file_lock: FileLock) -> None:
    ingest_lock.release()
    file_lock.release()


@asynccontextmanager
async def exclusive_ingest(settings: Settings) -> AsyncIterator[bool]:
    """Yields True while holding both ingest locks, or False (holding nothing) if busy."""
    file_lock = await acquire_ingest(settings)
    if file_lock is None:
        yield False
        return
    try:
        yield True
    finally:
        release_ingest(file_lock)


def ingest_running(settings: Settings) -> bool:
    return ingest_lock.locked() or _ingest_file_lock(settings).is_locked_elsewhere()


@dataclass(frozen=True)
class SourceOutcome:
    source: str
    search: str | None  # None when the whole source was skipped
    run_id: int | None  # None when skipped
    status: IngestStatus | None
    fetched: int = 0
    new: int = 0
    merged: int = 0
    updated: int = 0
    error: str | None = None
    configured: bool = True  # False when skipped for missing credentials


@dataclass(frozen=True)
class IngestSummary:
    outcomes: list[SourceOutcome]
    rescore: RescoreResult | None
    enrichment: EnrichSummary | None = None

    @property
    def ran(self) -> bool:
        return any(outcome.run_id is not None for outcome in self.outcomes)


@dataclass(frozen=True)
class FailureStreak:
    count: int
    last: IngestRun | None


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT})


def failure_streak(session: Session, source: str) -> FailureStreak:
    """Consecutive failed runs of `source`, newest first, up to its last success."""
    recent = session.exec(
        select(IngestRun)
        .where(col(IngestRun.source) == source, col(IngestRun.status) != IngestStatus.running)
        .order_by(col(IngestRun.started_at).desc())
        .limit(20)
    ).all()
    count = 0
    for run in recent:
        if run.status is not IngestStatus.failed:
            break
        count += 1
    return FailureStreak(count=count, last=recent[0] if recent else None)


def backoff_until(streak: FailureStreak, interval: timedelta) -> datetime | None:
    """After k consecutive failures, wait interval x 2^(k-1) (max 24h) from the last attempt:
    1 failure retries next cycle, 2 skip one cycle, 3 skip three, and so on."""
    if streak.count == 0 or streak.last is None:
        return None
    return streak.last.started_at + min(interval * (1 << (streak.count - 1)), MAX_BACKOFF)


def in_backoff(until: datetime | None, interval: timedelta, now: datetime) -> bool:
    # Half an interval of slack: scheduled cycles never land exactly on the boundary.
    return until is not None and now + interval / 2 < until


async def ingest_sources(
    session: Session,
    client: httpx.AsyncClient,
    settings: Settings,
    names: Sequence[str],
    searches: Sequence[SavedSearch],
    *,
    trigger: str,
    since_days: int | None = None,
    respect_backoff: bool = False,
    now: Callable[[], datetime] = utcnow,
) -> IngestSummary:
    """Run each search against each source (skipping sources without credentials, and with
    `respect_backoff` sources that keep failing), then rescore every job."""
    prefs = load_preferences(session)
    near = [
        (loc.latitude, loc.longitude)
        for loc in prefs.locations
        if loc.latitude is not None and loc.longitude is not None
    ]
    geocoder = CachedGeocoder(session, PostcodesIoGeocoder(client, near=near))
    interval = settings.schedule().cycle
    outcomes: list[SourceOutcome] = []

    for name in names:
        try:
            source = build_source(name, settings, client)
        except SourceNotConfiguredError as exc:
            outcomes.append(SourceOutcome(name, None, None, None, error=str(exc), configured=False))
            continue
        if respect_backoff:
            until = backoff_until(failure_streak(session, name), interval)
            if in_backoff(until, interval, now()):
                assert until is not None
                message = f"backing off after repeated failures until {until:%Y-%m-%d %H:%M} UTC"
                logger.warning("%s: %s", name, message)
                outcomes.append(SourceOutcome(name, None, None, None, error=message))
                continue

        # Sources that ignore the query (email alerts) run once, not once per saved search.
        source_searches = searches if getattr(source, "uses_query", True) else [ALERTS_SEARCH]
        for search in source_searches:
            if search.sources is not None and name not in search.sources:
                continue
            query = SearchQuery(
                keywords=search.keywords,
                location=search.location,
                distance_miles=search.distance_miles,
                min_salary=search.min_salary,
            )
            started = now()
            since = (
                started - timedelta(days=since_days)
                if since_days is not None
                else default_since(session, name, started, search.name)
            )
            run = await run_ingest(
                session,
                source,
                query,
                since,
                geocoder=geocoder,
                trigger=trigger,
                search=search.name,
                now=now,
            )
            outcomes.append(
                SourceOutcome(
                    source=run.source,
                    search=search.name,
                    run_id=run.id,
                    status=run.status,
                    fetched=run.fetched,
                    new=run.new,
                    merged=run.merged,
                    updated=run.updated,
                    error=run.error_message,
                )
            )
            if run.status is IngestStatus.failed:
                break  # the source is struggling: don't hit it with the remaining searches

    summary = IngestSummary(outcomes=outcomes, rescore=None)
    if not summary.ran:
        return summary
    # Score first (enrichment targets jobs that pass the filters), enrich, then rescore
    # so LLM-extracted fields count.
    rescore_jobs(session, prefs, now())
    enrichment = await enrich_all(session, client, settings, now())
    return IngestSummary(outcomes, rescore_jobs(session, prefs, now()), enrichment)
