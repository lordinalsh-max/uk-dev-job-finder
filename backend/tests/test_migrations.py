from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlmodel import SQLModel

import jobfinder.models  # noqa: F401  (registers tables)
from jobfinder.core.db import create_db_engine

BACKEND = Path(__file__).parents[1]


def _config(url: str) -> Config:
    config = Config(BACKEND / "alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["configure_logger"] = False
    return config


def test_migrations_match_models(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    command.upgrade(_config(url), "head")

    engine = create_db_engine(url)
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), SQLModel.metadata)
    engine.dispose()

    assert diff == [], "models changed without a migration: run `alembic revision --autogenerate`"


def test_downgrade_to_base(tmp_path: Path) -> None:
    config = _config(f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}")
    command.upgrade(config, "head")
    command.downgrade(config, "base")
