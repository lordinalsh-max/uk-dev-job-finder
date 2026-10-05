"""The always-on site (`jobfinder serve`): the API under /api and the built frontend, in one
process with no dev server. The frontend already calls /api/..., so it works unchanged.
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from jobfinder.core.config import get_settings
from jobfinder.main import app as api_app
from jobfinder.main import lifespan

_ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def upgrade_database() -> None:
    """Apply any pending migrations, so restarting after `git pull` is enough."""
    config = Config(_ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", get_settings().database_url)
    config.attributes["configure_logger"] = False  # keep our logging setup
    command.upgrade(config, "head")


def create_site(dist: Path, api: FastAPI = api_app) -> FastAPI:
    """Raises FileNotFoundError if the frontend hasn't been built."""
    root = dist.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise FileNotFoundError(f"{index} not found: run `pnpm build` in frontend/")

    # The API app's lifespan (the scheduler) runs here: mounted apps' lifespans don't.
    site = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    site.mount("/api", api)
    if (root / "assets").is_dir():
        site.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    @site.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        """Files in dist as-is; any other path is a client-side route, so index.html."""
        candidate = (root / path).resolve()
        if path and candidate.is_relative_to(root) and candidate.is_file():
            return FileResponse(candidate)
        # Never cached, so a rebuilt frontend shows up on the next load.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return site
