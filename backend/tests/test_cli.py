from collections.abc import Iterator
from pathlib import Path

import pytest
import respx
from sqlmodel import Session, SQLModel, select

from jobfinder.cli import main
from jobfinder.core.config import get_settings
from jobfinder.core.db import get_engine
from jobfinder.models import IngestRun, Job
from jobfinder.sources.reed import BASE_URL
from tests.conftest import load_fixture


@pytest.fixture
def db_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("REED_API_KEY", "test-key")
    get_settings.cache_clear()
    get_engine.cache_clear()
    yield url
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


@pytest.fixture
def migrated(db_url: str) -> str:
    SQLModel.metadata.create_all(get_engine())
    return db_url


@respx.mock
def test_ingest_reed_stores_jobs(migrated: str, capsys: pytest.CaptureFixture[str]) -> None:
    respx.get(f"{BASE_URL}/search").respond(json=load_fixture("reed/search_page1.json"))
    for job_id in (55001234, 55001235):
        respx.get(f"{BASE_URL}/jobs/{job_id}").respond(json=load_fixture(f"reed/job_{job_id}.json"))

    exit_code = main(["ingest", "--source", "reed", "--since-days", "36500"])

    assert exit_code == 0
    assert "reed: succeeded" in capsys.readouterr().out
    with Session(get_engine()) as session:
        assert len(session.exec(select(Job)).all()) == 2
        assert session.exec(select(IngestRun)).one().new == 2


def test_missing_api_key_exits_cleanly(
    migrated: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REED_API_KEY", "")
    get_settings.cache_clear()

    assert main(["ingest", "--source", "reed"]) == 2
    assert "REED_API_KEY is not set" in capsys.readouterr().err


def test_uninitialised_database_exits_cleanly(
    db_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["ingest", "--source", "reed"]) == 2
    assert "alembic upgrade head" in capsys.readouterr().err
