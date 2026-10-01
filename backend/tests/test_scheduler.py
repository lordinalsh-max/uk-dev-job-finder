from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlmodel import Session, select

from jobfinder.core.config import Settings
from jobfinder.models import IngestRun, IngestStatus, Job
from jobfinder.notifications import Notification
from jobfinder.pipeline import runner
from jobfinder.pipeline.runner import (
    FailureStreak,
    backoff_until,
    failure_streak,
    in_backoff,
    ingest_sources,
)
from jobfinder.scheduler import ALERT_AFTER_FAILURES, first_run_time, notify_after_run
from jobfinder.scoring.preferences import SavedSearch
from jobfinder.sources.base import RawJob, SearchQuery
from tests.conftest import FakeGeocoder

T0 = datetime(2026, 9, 29, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
INTERVAL = 6 * HOUR


def _run(session: Session, status: IngestStatus, started: datetime, **fields: Any) -> IngestRun:
    run = IngestRun(source="reed", trigger="scheduler", status=status, started_at=started, **fields)
    session.add(run)
    session.commit()
    return run


# --- Timing --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("last", "expected"),
    [
        pytest.param(None, T0 + timedelta(minutes=1), id="never run: soon"),
        pytest.param(T0 - 10 * HOUR, T0 + timedelta(minutes=1), id="overdue: soon"),
        pytest.param(T0 - 2 * HOUR, T0 + 4 * HOUR, id="recent: one interval after it"),
    ],
)
def test_first_run_time(last: datetime | None, expected: datetime) -> None:
    assert first_run_time(last, INTERVAL, T0) == expected


@pytest.mark.parametrize(
    ("failures", "next_cycles_skipped"),
    [
        (0, 0),
        (1, 0),  # retry on the next cycle
        (2, 1),  # skip one cycle
        (3, 3),
        (4, 3),  # 8 intervals would be 48h: capped at 24h, i.e. 3 cycles skipped
    ],
)
def test_backoff_schedule(failures: int, next_cycles_skipped: int) -> None:
    last = IngestRun(source="reed", trigger="x", status=IngestStatus.failed, started_at=T0)
    until = backoff_until(FailureStreak(failures, last), INTERVAL)
    # Scheduled cycles start a little before an exact interval after the last attempt.
    cycles = [T0 + INTERVAL * n - timedelta(minutes=2) for n in range(1, 8)]
    skipped = 0
    for cycle in cycles:
        if not in_backoff(until, INTERVAL, cycle):
            break
        skipped += 1
    assert skipped == next_cycles_skipped


def test_failure_streak_counts_back_to_last_success(session: Session) -> None:
    _run(session, IngestStatus.failed, T0 - 5 * HOUR)
    _run(session, IngestStatus.succeeded, T0 - 4 * HOUR)
    _run(session, IngestStatus.failed, T0 - 3 * HOUR)
    last = _run(session, IngestStatus.failed, T0 - 2 * HOUR)
    _run(session, IngestStatus.running, T0 - HOUR)  # in progress: ignored

    streak = failure_streak(session, "reed")

    assert streak.count == 2
    assert streak.last is not None
    assert streak.last.id == last.id


# --- ingest_sources: searches, windows, backoff ---------------------------------------------


class RecordingSource:
    name = "reed"

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[str, datetime, frozenset[str]]] = []
        self.fail = fail

    async def fetch(
        self, query: SearchQuery, since: datetime, known_ids: frozenset[str] = frozenset()
    ) -> list[RawJob]:
        self.calls.append((query.keywords, since, known_ids))
        if self.fail:
            raise RuntimeError("503 from Reed")
        return [
            RawJob(
                source="reed",
                source_id=f"{query.keywords}-1",
                url="https://reed.example/1",
                title=f"{query.keywords} role",
                company_name="Acme",
            )
        ]


@pytest.fixture
def source(monkeypatch: pytest.MonkeyPatch) -> RecordingSource:
    fake = RecordingSource()
    monkeypatch.setattr(runner, "build_source", lambda name, settings, client: fake)
    monkeypatch.setattr(runner, "CachedGeocoder", lambda session, inner: FakeGeocoder())
    return fake


SEARCHES = [
    SavedSearch(name="python", keywords="python developer"),
    SavedSearch(name="local", keywords="software developer", location="Swindon", distance_miles=25),
    SavedSearch(name="adzuna-only", keywords="golang", sources=["adzuna"]),
]


async def _ingest(session: Session, **kwargs: Any) -> runner.IngestSummary:
    async with httpx.AsyncClient() as client:
        return await ingest_sources(
            session, client, Settings(), ["reed"], SEARCHES, trigger="test", **kwargs
        )


@pytest.mark.anyio
async def test_runs_each_search_with_its_own_window(
    session: Session, source: RecordingSource
) -> None:
    _run(session, IngestStatus.succeeded, T0 - 2 * HOUR, search="python")

    summary = await _ingest(session, now=lambda: T0)

    assert [(o.search, o.status) for o in summary.outcomes] == [
        ("python", IngestStatus.succeeded),
        ("local", IngestStatus.succeeded),
    ]  # adzuna-only skipped for reed
    (python_kw, python_since, _), (local_kw, local_since, _) = source.calls
    assert (python_kw, local_kw) == ("python developer", "software developer")
    assert python_since == T0 - 2 * HOUR - timedelta(days=1)  # last run minus overlap
    assert local_since == T0 - timedelta(days=7)  # never run: default lookback
    assert summary.rescore is not None
    assert summary.rescore.scored == 2


@pytest.mark.anyio
async def test_known_listings_are_passed_to_the_source(
    session: Session, source: RecordingSource
) -> None:
    await _ingest(session, now=lambda: T0)
    source.calls.clear()

    await _ingest(session, now=lambda: T0 + HOUR)

    assert source.calls[0][2] == frozenset({"python developer-1", "software developer-1"})


@pytest.mark.anyio
async def test_failing_source_stops_after_first_search_and_backs_off(
    session: Session, source: RecordingSource
) -> None:
    source.fail = True
    summary = await _ingest(session, now=lambda: T0)
    assert [o.search for o in summary.outcomes] == ["python"]  # didn't try "local"

    await _ingest(session, now=lambda: T0 + INTERVAL)  # second failure
    skipped = await _ingest(session, respect_backoff=True, now=lambda: T0 + 2 * INTERVAL - HOUR)
    manual = await _ingest(session, now=lambda: T0 + 2 * INTERVAL - HOUR)

    assert skipped.outcomes[0].run_id is None
    assert "backing off" in (skipped.outcomes[0].error or "")
    assert manual.outcomes[0].run_id is not None  # "Fetch now" ignores backoff


# --- Notifications after a scheduled run -----------------------------------------------------


class RecordingNotifier:
    def __init__(self) -> None:
        self.sent: list[Notification] = []

    async def send(self, notification: Notification) -> None:
        self.sent.append(notification)


@pytest.mark.anyio
async def test_alerts_once_when_a_source_reaches_the_failure_threshold(session: Session) -> None:
    notifier = RecordingNotifier()
    summary = runner.IngestSummary(
        outcomes=[runner.SourceOutcome("reed", "python", 1, IngestStatus.failed)], rescore=None
    )
    settings = Settings()

    for n in range(ALERT_AFTER_FAILURES + 1):
        _run(session, IngestStatus.failed, T0 + n * HOUR, error_message="HTTPStatusError: 503")
        await notify_after_run(session, notifier, summary, settings)

    alerts = [n for n in notifier.sent if "failed" in n.title]
    assert len(alerts) == 1
    assert alerts[0].title == "reed has failed 3 times in a row"
    assert "503" in alerts[0].message


@pytest.mark.anyio
async def test_notify_after_run_sends_matches(session: Session) -> None:
    session.add(
        Job(
            source="reed",
            source_id="1",
            url="u",
            title="Python Dev",
            company_name="Acme",
            score=90,
            first_seen_at=T0,
            last_seen_at=T0,
        )
    )
    session.commit()
    notifier = RecordingNotifier()

    await notify_after_run(
        session, notifier, runner.IngestSummary(outcomes=[], rescore=None), Settings()
    )

    assert [n.title for n in notifier.sent] == ["1 new job match"]
    job = session.exec(select(Job)).one()
    assert job.notified_at is not None


@pytest.mark.anyio
async def test_query_less_sources_run_once_per_cycle(
    session: Session, source: RecordingSource
) -> None:
    source.uses_query = False  # type: ignore[attr-defined]

    summary = await _ingest(session, now=lambda: T0)

    assert [o.search for o in summary.outcomes] == ["alerts"]
    assert len(source.calls) == 1
