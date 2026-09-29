import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx
from sqlmodel import Session, SQLModel, select

from jobfinder.cli import main
from jobfinder.core.config import get_settings
from jobfinder.core.db import get_engine
from jobfinder.models import IngestRun, Job, JobListing
from jobfinder.pipeline import location
from jobfinder.sources import adzuna, reed
from tests.conftest import load_fixture


@pytest.fixture
def db_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("REED_API_KEY", "test-key")
    monkeypatch.setenv("ADZUNA_APP_ID", "")
    monkeypatch.setenv("ADZUNA_APP_KEY", "")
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


def _mock_reed() -> None:
    respx.get(f"{reed.BASE_URL}/search").respond(json=load_fixture("reed/search_page1.json"))
    for job_id in (55001234, 55001235):
        respx.get(f"{reed.BASE_URL}/jobs/{job_id}").respond(
            json=load_fixture(f"reed/job_{job_id}.json")
        )


def _mock_postcodes() -> None:
    def places(request: httpx.Request) -> httpx.Response:
        name = request.url.params["q"].lower()
        fixture = {"london": "places_london", "manchester": "places_manchester"}.get(
            name, "places_empty"
        )
        return httpx.Response(200, json=load_fixture(f"postcodes/{fixture}.json"))

    respx.get(f"{location.BASE_URL}/places").mock(side_effect=places)


@respx.mock
def test_ingest_reed_stores_normalised_jobs(
    migrated: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _mock_reed()
    _mock_postcodes()

    exit_code = main(["ingest", "--source", "reed", "--since-days", "36500"])

    assert exit_code == 0
    assert "reed/default: succeeded" in capsys.readouterr().out
    with Session(get_engine()) as session:
        jobs = session.exec(select(Job)).all()
        assert {job.location_normalised for job in jobs} == {"London", "Manchester"}
        assert len(session.exec(select(JobListing)).all()) == 2
        assert session.exec(select(IngestRun)).one().new == 2


@respx.mock
def test_ingest_all_merges_across_sources_and_skips_unconfigured(
    migrated: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    get_settings.cache_clear()
    _mock_reed()
    _mock_postcodes()
    respx.get(f"{adzuna.BASE_URL}/1").respond(json=load_fixture("adzuna/search_page1.json"))

    assert main(["ingest", "--source", "all", "--since-days", "36500"]) == 0

    out = capsys.readouterr().out
    assert "reed/default: succeeded" in out
    assert "adzuna/default: succeeded" in out
    with Session(get_engine()) as session:
        # Adzuna's "Senior Python Developer (Hybrid)" at "Acme Fintech" is Reed's job 55001234.
        adzuna_run = session.exec(select(IngestRun).where(IngestRun.source == "adzuna")).one()
        assert (adzuna_run.new, adzuna_run.merged) == (1, 1)
        assert len(session.exec(select(Job)).all()) == 3
        assert len(session.exec(select(JobListing)).all()) == 4


def test_all_with_no_credentials_exits_2(
    migrated: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("REED_API_KEY", "")
    get_settings.cache_clear()

    assert main(["ingest", "--source", "all"]) == 2
    err = capsys.readouterr().err
    assert "REED_API_KEY is not set" in err
    assert "ADZUNA_APP_ID is not set" in err


def test_uninitialised_database_exits_cleanly(
    db_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["ingest", "--source", "reed"]) == 2
    assert "alembic upgrade head" in capsys.readouterr().err


@respx.mock
def test_preferences_load_geocodes_saves_and_rescores(
    migrated: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _mock_reed()
    _mock_postcodes()
    assert main(["ingest", "--source", "reed", "--since-days", "36500"]) == 0
    prefs_file = tmp_path / "prefs.json"
    prefs_file.write_text(
        json.dumps(
            {
                "locations": [{"name": "London", "max_commute_miles": 25}],
                "must_have_tech": ["python", "cobol"],
                "accepted_contract_types": ["permanent", "unknown"],
            }
        ),
        encoding="utf-8",
    )
    capsys.readouterr()

    assert main(["preferences", "load", str(prefs_file)]) == 0

    captured = capsys.readouterr()
    assert "never match: cobol" in captured.err
    assert "scored 2 jobs, 1 pass your filters" in captured.out
    assert main(["preferences", "show"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["locations"][0]["latitude"] == pytest.approx(51.50732)
    assert shown["must_have_tech"] == ["Python", "cobol"]

    assert main(["top"]) == 0
    top = capsys.readouterr().out
    assert "Senior Python Developer - Acme Fintech Ltd" in top
    assert "Contract React Developer" not in top  # contract, filtered out

    assert main(["top", "--all"]) == 0
    assert "EXCLUDED: contract contracts not accepted" in capsys.readouterr().out


def test_preferences_load_rejects_invalid_file(
    migrated: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"seniority_min": "lead", "seniority_max": "junior"}', encoding="utf-8")

    assert main(["preferences", "load", str(bad)]) == 2
    assert "seniority_min is above seniority_max" in capsys.readouterr().err
