from fastapi import FastAPI

from jobfinder import __version__
from jobfinder.api import health
from jobfinder.core.config import get_settings
from jobfinder.core.logging import configure_logging


def create_app() -> FastAPI:
    configure_logging(get_settings().log_level)

    app = FastAPI(title="Job Finder", version=__version__)
    app.include_router(health.router)
    return app


app = create_app()
