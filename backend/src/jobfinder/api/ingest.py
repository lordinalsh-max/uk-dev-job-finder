import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlmodel import Session, col, select

from jobfinder.api.deps import SessionDep
from jobfinder.api.schemas import IngestRequest, IngestRunOut, IngestRuns, IngestStarted
from jobfinder.core.config import get_settings
from jobfinder.core.db import get_engine
from jobfinder.core.locks import FileLock
from jobfinder.models import IngestRun
from jobfinder.pipeline.runner import (
    acquire_ingest,
    http_client,
    ingest_running,
    ingest_sources,
    release_ingest,
)
from jobfinder.scheduler import next_run_time
from jobfinder.scoring.preferences import SavedSearch, load_preferences
from jobfinder.sources.registry import SOURCE_NAMES

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ingest"])

# Keep references so running tasks aren't garbage-collected.
_tasks: set[asyncio.Task[None]] = set()


async def _run_in_background(request: IngestRequest, names: list[str], file_lock: FileLock) -> None:
    """Runs after the response. The caller has already acquired the ingest locks."""
    try:
        async with http_client() as client:
            with Session(get_engine()) as session:
                searches = (
                    [
                        SavedSearch(
                            name="api",
                            keywords=request.keywords,
                            location=request.location,
                            distance_miles=request.distance_miles,
                        )
                    ]
                    if request.keywords
                    else load_preferences(session).searches
                )
                await ingest_sources(
                    session,
                    client,
                    get_settings(),
                    names,
                    searches,
                    trigger="api",
                    since_days=request.since_days,
                )
    except Exception:
        logger.exception("background ingest failed")
    finally:
        release_ingest(file_lock)


@router.post("/ingest/run", operation_id="runIngest", status_code=202)
async def run_ingest(request: IngestRequest) -> IngestStarted:
    """Start fetching in the background (saved searches unless `keywords` is given).
    Poll GET /ingest/runs for progress."""
    names = request.sources or list(SOURCE_NAMES)
    unknown = sorted(set(names) - set(SOURCE_NAMES))
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown sources: {', '.join(unknown)}")
    file_lock = await acquire_ingest(get_settings())
    if file_lock is None:
        raise HTTPException(status_code=409, detail="an ingest is already running")
    task = asyncio.create_task(_run_in_background(request, names, file_lock))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return IngestStarted(sources=names)


@router.get("/ingest/runs", operation_id="listIngestRuns")
def list_ingest_runs(
    session: SessionDep, limit: Annotated[int, Query(ge=1, le=200)] = 20
) -> IngestRuns:
    runs = session.exec(
        select(IngestRun).order_by(col(IngestRun.started_at).desc()).limit(limit)
    ).all()
    settings = get_settings()
    return IngestRuns(
        running=ingest_running(settings),
        next_scheduled_run=next_run_time(session, settings),
        runs=[IngestRunOut.model_validate(run, from_attributes=True) for run in runs],
    )
