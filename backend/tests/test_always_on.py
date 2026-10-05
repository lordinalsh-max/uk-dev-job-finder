"""Always-on running: the fetch schedule, cross-process locks, the served site, the watchdog
and staleness."""

from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlmodel import Session, SQLModel, select

from jobfinder import scheduler
from jobfinder.core.config import Settings, get_settings
from jobfinder.core.db import get_engine
from jobfinder.core.locks import FileLock, lock_path
from jobfinder.core.logging import configure_logging
from jobfinder.core.schedule import Schedule, parse_times
from jobfinder.models import IngestRun, IngestStatus, SchedulerCycle
from jobfinder.notifications import Notification
from jobfinder.pipeline import runner
from jobfinder.pipeline.runner import exclusive_ingest, ingest_running

LONDON = ZoneInfo("Europe/London")
TWICE = Schedule(times=(time(7, 30), time(18, 0)), tz=LONDON, interval=timedelta(hours=6))


def london(day: int, hour: int, minute: int = 0, month: int = 10) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=LONDON).astimezone(UTC)


# --- Schedule -------------------------------------------------------------------------------


def test_parse_times() -> None:
    assert parse_times(" 18:00, 07:30,07:30 ") == (time(7, 30), time(18, 0))
    assert parse_times("") == ()
    with pytest.raises(ValueError, match="HH:MM"):
        parse_times("7.30")


@pytest.mark.parametrize(
    ("last", "now", "due"),
    [
        pytest.param(None, london(5, 3), True, id="first start: fetch straight away"),
        pytest.param(london(5, 7, 31), london(5, 12), False, id="morning done"),
        pytest.param(london(5, 7, 31), london(5, 18, 1), True, id="evening slot passed"),
        pytest.param(london(5, 18, 2), london(5, 23), False, id="evening done"),
        pytest.param(london(5, 18, 2), london(6, 7, 29), False, id="just before morning"),
        pytest.param(london(4, 18), london(6, 9), True, id="off all night and day: catch up"),
        pytest.param(london(5, 6), london(5, 7, 30), True, id="exactly on the slot"),
    ],
)
def test_due(last: datetime | None, now: datetime, due: bool) -> None:
    assert TWICE.due(last, now) is due


def test_missed_slots_collapse_into_one_run() -> None:
    now = london(7, 12)  # PC was off since the 4th
    assert TWICE.due(london(4, 18), now)
    assert not TWICE.due(now, now + timedelta(minutes=5))  # the catch-up counts for both


@pytest.mark.parametrize(
    ("now", "expected_local"),
    [
        # Clocks go back on 25 October 2026 and forward on 29 March 2026: slots stay at
        # 07:30 and 18:00 local time either side of the change.
        (london(25, 12), (25, 18, 0)),
        (london(25, 19), (26, 7, 30)),
        (london(29, 1, month=3), (29, 7, 30)),
    ],
)
def test_slots_follow_local_time_across_dst(
    now: datetime, expected_local: tuple[int, int, int]
) -> None:
    upcoming = TWICE.next_slot(now)
    assert upcoming is not None
    local = upcoming.astimezone(LONDON)
    assert (local.day, local.hour, local.minute) == expected_local


def test_next_run_and_cycle() -> None:
    assert TWICE.next_run(london(5, 7, 31), london(5, 9)) == london(5, 18)
    assert TWICE.next_run(london(4, 18), london(5, 9)) == london(5, 9)  # overdue: now
    assert TWICE.cycle == timedelta(hours=10, minutes=30)

    every_6h = Schedule(times=(), tz=LONDON, interval=timedelta(hours=6))
    assert every_6h.due(london(5, 9), london(5, 15))
    assert not every_6h.due(london(5, 9), london(5, 14))
    assert every_6h.next_run(london(5, 9), london(5, 10)) == london(5, 15)
    assert every_6h.cycle == timedelta(hours=6)


def test_settings_validate_schedule() -> None:
    assert Settings(ingest_times="07:30,18:00").schedule().times == TWICE.times
    with pytest.raises(ValidationError, match="HH:MM"):
        Settings(ingest_times="morning")
    with pytest.raises(ValidationError, match="unknown timezone"):
        Settings(timezone="Mars/Olympus")


# --- Locks ----------------------------------------------------------------------------------


def test_file_lock_is_exclusive_until_released(tmp_path: Path) -> None:
    path = tmp_path / "x.lock"
    first, second = FileLock(path), FileLock(path)

    assert first.acquire()
    assert not second.acquire()
    assert second.is_locked_elsewhere()
    assert first.acquire()  # already held: still true

    first.release()
    assert not second.is_locked_elsewhere()
    with second:
        assert second.acquire()
        assert first.is_locked_elsewhere()
    assert not first.is_locked_elsewhere()  # released on exit


def test_lock_path_sits_beside_the_database(tmp_path: Path) -> None:
    db = tmp_path / "jobs.db"
    assert lock_path(f"sqlite:///{db.as_posix()}", "ingest") == tmp_path / (
        "jobs.db.ingest.jobfinder-lock"
    )
    assert lock_path("sqlite://", "ingest").suffix == ".jobfinder-lock"


@pytest.fixture
def db_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A file database (so file locks are real), migrated, with backups in tmp."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'app.db').as_posix()}")
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    get_settings.cache_clear()
    get_engine.cache_clear()
    SQLModel.metadata.create_all(get_engine())
    yield tmp_path
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


@pytest.mark.anyio
async def test_ingest_is_exclusive_across_processes(db_env: Path) -> None:
    settings = get_settings()
    other_process = FileLock(lock_path(settings.database_url, "ingest"))
    assert other_process.acquire()
    try:
        assert ingest_running(settings)
        async with exclusive_ingest(settings) as acquired:
            assert not acquired
    finally:
        other_process.release()

    async with exclusive_ingest(settings) as acquired:
        assert acquired
        assert ingest_running(settings)
        async with exclusive_ingest(settings) as nested:
            assert not nested  # same process: the asyncio lock
    assert not ingest_running(settings)


@pytest.mark.anyio
async def test_only_one_process_schedules(db_env: Path) -> None:
    settings = get_settings()
    other_process = FileLock(lock_path(settings.database_url, "scheduler"))
    assert other_process.acquire()
    try:
        assert scheduler.start_scheduler(settings) is None
        assert scheduler.scheduler_running_elsewhere(settings)
    finally:
        other_process.release()

    started = scheduler.start_scheduler(settings)
    try:
        assert started is not None
        assert scheduler.scheduler_running()
        assert started.get_job(scheduler.WATCHDOG_JOB_ID) is not None
        assert other_process.is_locked_elsewhere()
    finally:
        scheduler.stop_scheduler()
    assert not other_process.is_locked_elsewhere()


# --- Watchdog -------------------------------------------------------------------------------


def _cycles() -> list[SchedulerCycle]:
    with Session(get_engine()) as session:
        return list(session.exec(select(SchedulerCycle)).all())


@pytest.mark.anyio
async def test_watchdog_records_a_cycle_and_does_not_loop(
    db_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No source has credentials (conftest), so the cycle runs nothing, like a cycle where
    # every source is backing off. It must still count, or the watchdog would loop.
    now = [london(5, 7, 35)]
    monkeypatch.setattr(scheduler, "utcnow", lambda: now[0])

    await scheduler.watchdog()
    assert [(c.outcome, c.sources_run) for c in _cycles()] == [("ok", 0)]
    assert len(list((db_env / "backups").glob("*.db"))) == 1  # first backup taken too

    now[0] = london(5, 7, 40)
    await scheduler.watchdog()
    assert len(_cycles()) == 1  # not due again until 18:00

    now[0] = london(5, 18, 3)
    await scheduler.watchdog()
    assert len(_cycles()) == 2


@pytest.mark.anyio
async def test_watchdog_waits_while_another_fetch_runs(
    db_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "utcnow", lambda: london(5, 8))
    other_process = FileLock(lock_path(get_settings().database_url, "ingest"))
    with other_process:
        assert other_process.acquire()
        await scheduler.watchdog()
        assert _cycles() == []  # nothing recorded: retried on the next tick
    await scheduler.watchdog()
    assert len(_cycles()) == 1


@pytest.mark.anyio
async def test_failed_cycle_is_recorded(db_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("database locked")

    monkeypatch.setattr(scheduler, "ingest_sources", boom)
    assert await scheduler.scheduled_ingest() is None
    (cycle,) = _cycles()
    assert (cycle.outcome, cycle.error_message) == ("error", "RuntimeError: database locked")


# --- Staleness ------------------------------------------------------------------------------


class RecordingNotifier:
    def __init__(self) -> None:
        self.sent: list[Notification] = []

    async def send(self, notification: Notification) -> None:
        self.sent.append(notification)


@pytest.mark.anyio
async def test_stale_source_alerts_once(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(ingest_times="07:30,18:00")
    last_ok = london(1, 7, 30)
    session.add(
        IngestRun(
            source="reed", trigger="scheduler", status=IngestStatus.succeeded, started_at=last_ok
        )
    )
    session.commit()
    summary = runner.IngestSummary(
        outcomes=[
            runner.SourceOutcome("reed", None, None, None, error="backing off"),
            runner.SourceOutcome("adzuna", None, None, None, error="not set", configured=False),
        ],
        rescore=None,
    )
    stale_at = last_ok + settings.schedule().cycle * scheduler.STALE_AFTER_CYCLES
    notifier = RecordingNotifier()

    # Cycle before the threshold: nothing. First cycle after it: one alert. Next: silent.
    for previous, now in [
        (last_ok, stale_at - timedelta(hours=1)),
        (stale_at - timedelta(hours=1), stale_at + timedelta(hours=9)),
        (stale_at + timedelta(hours=9), stale_at + timedelta(hours=20)),
    ]:
        monkeypatch.setattr(scheduler, "utcnow", lambda now=now: now)
        await scheduler.notify_after_run(session, notifier, summary, settings, previous)

    assert [n.title for n in notifier.sent] == ["No new data from reed"]
    assert (notifier.sent[0].click or "").endswith("/status")


def test_status_reports_stale_and_scheduler(db_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jobfinder.main import app

    monkeypatch.setenv("REED_API_KEY", "key")
    get_settings.cache_clear()
    with Session(get_engine()) as session:
        session.add(
            IngestRun(
                source="reed",
                trigger="scheduler",
                status=IngestStatus.succeeded,
                started_at=datetime.now(UTC) - timedelta(days=3),
            )
        )
        session.add(SchedulerCycle(started_at=datetime.now(UTC) - timedelta(hours=2), outcome="ok"))
        session.commit()

    with TestClient(app) as client:
        status = client.get("/system/status").json()

    reed = next(s for s in status["sources"] if s["name"] == "reed")
    assert reed["state"] == "stale"
    sched = status["scheduler"]
    assert sched["times"] == ["07:30", "18:00"]
    assert sched["timezone"] == "Europe/London"
    assert sched["last_cycle_outcome"] == "ok"
    assert (sched["running_here"], sched["running_elsewhere"]) == (False, False)


# --- Served site and logs -------------------------------------------------------------------


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>Job Finder</title>")
    (root / "assets" / "app.js").write_text("console.log('hi')")
    (root / "robots.txt").write_text("User-agent: *")
    (tmp_path / "secret.txt").write_text("outside dist")
    return root


def test_site_serves_api_and_frontend(dist: Path) -> None:
    from jobfinder.site import create_site

    with TestClient(create_site(dist)) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        missing = client.get("/api/nope")
        assert missing.status_code == 404
        assert missing.json() == {"detail": "Not Found"}

        for route in ["/", "/tracker", "/jobs/12", "/../secret.txt"]:
            page = client.get(route)
            assert page.status_code == 200, route
            assert "<title>Job Finder</title>" in page.text, route
        assert client.get("/").headers["cache-control"] == "no-cache"
        assert client.get("/assets/app.js").text == "console.log('hi')"
        assert client.get("/robots.txt").text == "User-agent: *"


def test_site_needs_a_built_frontend(tmp_path: Path) -> None:
    from jobfinder.site import create_site

    with pytest.raises(FileNotFoundError, match="pnpm build"):
        create_site(tmp_path / "missing")


def test_logs_also_go_to_a_rotating_file(tmp_path: Path) -> None:
    import logging

    root = logging.getLogger()
    saved = root.handlers[:], root.level
    log_file = tmp_path / "logs" / "app.log"
    try:
        configure_logging("INFO", "text", log_file)
        logging.getLogger("jobfinder.test").info("hello", extra={"source": "reed"})
        for handler in root.handlers:
            handler.flush()
        assert "hello [source=reed]" in log_file.read_text(encoding="utf-8")
    finally:
        for handler in root.handlers:
            if isinstance(handler, logging.FileHandler):
                handler.close()
        root.handlers[:], level = saved
        root.setLevel(level)
