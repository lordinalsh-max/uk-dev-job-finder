from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from jobfinder import __version__
from jobfinder.api import (
    applications,
    features,
    health,
    ingest,
    jobs,
    preferences,
    stats,
    system,
)
from jobfinder.core.config import get_settings
from jobfinder.core.logging import configure_logging
from jobfinder.scheduler import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if settings.enable_scheduler:
        start_scheduler(settings)
        try:
            yield
        finally:
            stop_scheduler()
    else:
        yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format, settings.log_file)

    app = FastAPI(title="Job Finder", version=__version__, lifespan=lifespan)
    for module in (health, jobs, applications, preferences, ingest, stats, features, system):
        app.include_router(module.router)
    return app


app = create_app()
