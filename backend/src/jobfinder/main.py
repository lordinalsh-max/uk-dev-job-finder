import logging

from fastapi import FastAPI

from jobfinder import __version__
from jobfinder.api import health
from jobfinder.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)

    app = FastAPI(title="Job Finder", version=__version__)
    app.include_router(health.router)
    return app


app = create_app()
