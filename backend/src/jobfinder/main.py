from fastapi import FastAPI

from jobfinder import __version__
from jobfinder.api import health, ingest, jobs, preferences, stats
from jobfinder.core.config import get_settings
from jobfinder.core.logging import configure_logging


def create_app() -> FastAPI:
    configure_logging(get_settings().log_level)

    app = FastAPI(title="Job Finder", version=__version__)
    for module in (health, jobs, preferences, ingest, stats):
        app.include_router(module.router)
    return app


app = create_app()
