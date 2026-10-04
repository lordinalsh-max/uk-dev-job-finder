import json
import logging
import sqlite3
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, select

from jobfinder.cli import main
from jobfinder.core.backup import backup_database, list_backups, sqlite_path
from jobfinder.core.config import Settings, get_settings
from jobfinder.core.db import get_engine
from jobfinder.core.logging import JsonFormatter, TextFormatter
from jobfinder.demo import BLANKED, seed
from jobfinder.models import Application, IngestRun, Job
from jobfinder.scoring.preferences import load_preferences

T0 = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)


def _record(**extra: object) -> logging.LogRecord:
    record = logging.LogRecord("jobfinder.x", logging.INFO, "f.py", 1, "ingest %s", ("reed",), None)
    record.__dict__.update(extra)
    return record


# --- Logging --------------------------------------------------------------------------------


def test_json_logs_keep_context_as_fields() -> None:
    line = JsonFormatter().format(_record(source="reed", new=3))
    entry = json.loads(line)
    assert entry["message"] == "ingest reed"
    assert (entry["level"], entry["logger"]) == ("INFO", "jobfinder.x")
    assert (entry["source"], entry["new"]) == ("reed", 3)
    assert entry["ts"].endswith("+00:00")


def test_json_logs_include_tracebacks() -> None:
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "failed", None, sys.exc_info())
    entry = json.loads(JsonFormatter().format(record))
    assert "RuntimeError: boom" in entry["exception"]


def test_text_logs_append_context() -> None:
    assert TextFormatter().format(_record(new=3)).endswith("ingest reed [new=3]")
    assert TextFormatter().format(_record()).endswith("ingest reed")


# --- Backups --------------------------------------------------------------------------------


def _make_db(path: Path) -> str:
    with sqlite3.connect(path) as db:
        db.execute("create table t (x integer)")
        db.execute("insert into t values (42)")
    return f"sqlite:///{path.as_posix()}"


def test_backup_copies_database_and_prunes(tmp_path: Path) -> None:
    url = _make_db(tmp_path / "live.db")
    out = tmp_path / "backups"
    (out).mkdir()
    (out / "notes.txt").write_text("not a backup")

    for hours in range(4):
        backup_database(url, out, keep=2, now=T0 + timedelta(hours=hours))

    backups = list_backups(out)
    assert [b.taken_at for b in backups] == [T0 + timedelta(hours=3), T0 + timedelta(hours=2)]
    assert backups[0].path.name == "jobfinder-20261001-120000.db"
    assert (out / "notes.txt").exists()  # only our own files are pruned
    with sqlite3.connect(backups[0].path) as copy:
        assert copy.execute("select x from t").fetchall() == [(42,)]


@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///:memory:", "postgresql://h/db"])
def test_backup_needs_a_sqlite_file(url: str) -> None:
    with pytest.raises(ValueError, match="file-based SQLite"):
        sqlite_path(url)


def test_list_backups_of_missing_directory(tmp_path: Path) -> None:
    assert list_backups(tmp_path / "nope") == []


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    url = _make_db(tmp_path / "cli.db")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    get_settings.cache_clear()
    get_engine.cache_clear()

    SQLModel.metadata.create_all(get_engine())
    yield tmp_path / "backups"
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


def test_backup_cli(cli_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["backup", "--list"]) == 0
    assert "no backups" in capsys.readouterr().out

    assert main(["backup"]) == 0
    assert "backed up to" in capsys.readouterr().out
    assert len(list_backups(cli_env)) == 1

    assert main(["backup", "--list"]) == 0
    assert "jobfinder-" in capsys.readouterr().out


# --- Demo data ------------------------------------------------------------------------------


def test_demo_seed_is_offline_and_scored(session: Session) -> None:
    seed(session, T0)  # FakeGeocoder isn't even needed: locations carry coordinates

    jobs = session.exec(select(Job)).all()
    assert len(jobs) >= 6
    assert all(job.score is not None for job in jobs)
    assert {job.filtered_out for job in jobs} == {True, False}
    assert len(session.exec(select(Application)).all()) == 2
    assert session.exec(select(IngestRun)).first() is not None
    assert load_preferences(session).profile


def test_demo_blanks_every_credential_setting() -> None:
    secret_fields = {
        name.upper()
        for name, field in Settings.model_fields.items()
        if "SecretStr" in str(field.annotation)
    }
    assert secret_fields <= set(BLANKED)


def test_scheduled_backup_never_raises(
    cli_env: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from jobfinder import scheduler

    scheduler.scheduled_backup()
    assert len(list_backups(cli_env)) == 1

    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    get_settings.cache_clear()
    scheduler.scheduled_backup()  # logged, not raised
    assert "scheduled backup failed" in caplog.text


@pytest.mark.anyio
async def test_scheduler_adds_backup_job_unless_disabled(cli_env: Path) -> None:
    from jobfinder import scheduler

    for hours, expected in [(24.0, True), (0.0, False)]:
        settings = get_settings().model_copy(update={"backup_interval_hours": hours})
        started = scheduler.start_scheduler(settings)
        try:
            assert (started.get_job(scheduler.BACKUP_JOB_ID) is not None) is expected
            assert started.get_job(scheduler.JOB_ID) is not None
        finally:
            scheduler.stop_scheduler()
