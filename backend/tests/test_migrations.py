from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import text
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


def test_listings_migration_carries_existing_jobs(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    config = _config(url)
    command.upgrade(config, "642a03839f04")  # Phase 1 schema: raw_payload on job
    engine = create_db_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO job (source, source_id, url, title, company_name, remote_policy,"
                " salary_period, contract_type, ir35, tech_stack, description, first_seen_at,"
                " last_seen_at, status, raw_payload) VALUES ('reed', '1', 'https://r/1', 'Dev',"
                " 'Acme', 'unknown', 'unknown', 'unknown', 'unknown', '[]', '',"
                " '2026-09-01 00:00:00', '2026-09-02 00:00:00', 'new', '{\"jobId\": 1}')"
            )
        )

    command.upgrade(config, "head")
    with engine.connect() as connection:
        listing = connection.execute(
            text("SELECT job_id, source, source_id, url, raw_payload FROM joblisting")
        ).one()
        assert tuple(listing) == (1, "reed", "1", "https://r/1", '{"jobId": 1}')

    command.downgrade(config, "642a03839f04")
    with engine.connect() as connection:
        payload = connection.execute(text("SELECT raw_payload FROM job")).scalar_one()
        assert payload == '{"jobId": 1}'
    engine.dispose()


def test_downgrade_to_base(tmp_path: Path) -> None:
    config = _config(f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}")
    command.upgrade(config, "head")
    command.downgrade(config, "base")
