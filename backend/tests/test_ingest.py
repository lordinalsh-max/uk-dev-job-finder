from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlmodel import Session, col, select

from jobfinder.models import (
    ContractType,
    IngestRun,
    IngestStatus,
    Job,
    JobListing,
    JobStatus,
    RemotePolicy,
    SalaryPeriod,
)
from jobfinder.pipeline.dedupe import (
    TITLE_MATCH_THRESHOLD,
    salaries_compatible,
    seniority_words,
    title_similarity,
)
from jobfinder.pipeline.ingest import DEFAULT_LOOKBACK, RUN_OVERLAP, default_since, run_ingest
from jobfinder.sources.base import RawJob, SearchQuery
from tests.conftest import FakeGeocoder

pytestmark = pytest.mark.anyio

QUERY = SearchQuery(keywords="developer")
T0 = datetime(2026, 9, 29, 9, 0, tzinfo=UTC)


def _reed(source_id: str = "1", **overrides: object) -> RawJob:
    fields: dict[str, object] = {
        "source": "reed",
        "source_id": source_id,
        "url": f"https://reed.example/{source_id}",
        "title": "Senior Python Developer",
        "company_name": "Acme Fintech Ltd",
        "location_raw": "London",
        "salary_min": 75_000,
        "salary_max": 90_000,
        "salary_period": SalaryPeriod.annual,
        "contract_type": ContractType.permanent,
        "description": (
            "<p>Full description. FastAPI, PostgreSQL. Hybrid, 2 days a week in the office.</p>"
        ),
        "posted_at": T0 - timedelta(days=2),
        "payload": {"id": source_id},
    }
    return RawJob.model_validate({**fields, **overrides})


def _adzuna(source_id: str = "a1", **overrides: object) -> RawJob:
    fields: dict[str, object] = {
        "source": "adzuna",
        "source_id": source_id,
        "url": f"https://adzuna.example/{source_id}",
        "title": "Senior <strong>Python</strong> Developer (Hybrid)",
        "company_name": "ACME FINTECH",
        "location_raw": "London, UK",
        "description": "Snippet…",
        "posted_at": T0 - timedelta(days=3),
        "payload": {"id": source_id},
    }
    return RawJob.model_validate({**fields, **overrides})


class FakeSource:
    def __init__(self, name: str, jobs: list[RawJob] | Exception) -> None:
        self.name = name
        self.jobs = jobs

    async def fetch(
        self, query: SearchQuery, since: datetime, known_ids: frozenset[str] = frozenset()
    ) -> list[RawJob]:
        if isinstance(self.jobs, Exception):
            raise self.jobs
        return self.jobs


def _clock(start: datetime) -> Iterator[datetime]:
    current = start
    while True:
        yield current
        current += timedelta(seconds=1)


async def _ingest(
    session: Session, name: str, jobs: list[RawJob] | Exception, start: datetime = T0
) -> IngestRun:
    ticks = _clock(start)
    return await run_ingest(
        session,
        FakeSource(name, jobs),
        QUERY,
        start - timedelta(days=7),
        geocoder=FakeGeocoder(),
        trigger="test",
        now=lambda: next(ticks),
    )


def _jobs(session: Session) -> list[Job]:
    return list(session.exec(select(Job).order_by(col(Job.id))).all())


def _listings(session: Session, job: Job) -> list[JobListing]:
    return list(session.exec(select(JobListing).where(col(JobListing.job_id) == job.id)).all())


async def test_new_job_is_normalised_and_stored_with_listing(session: Session) -> None:
    run = await _ingest(session, "reed", [_reed()])

    assert run.status is IngestStatus.succeeded
    assert (run.fetched, run.new, run.merged, run.updated) == (1, 1, 0, 0)
    (job,) = _jobs(session)
    assert (
        job.description
        == "Full description. FastAPI, PostgreSQL. Hybrid, 2 days a week in the office."
    )
    assert job.remote_policy is RemotePolicy.hybrid
    assert (job.location_normalised, job.region) == ("London", "London")
    assert job.latitude == pytest.approx(51.50732)
    assert (job.salary_annual_min, job.salary_annual_max) == (75_000, 90_000)
    assert job.company_key == "acme fintech"
    assert job.dedupe_hash
    (listing,) = _listings(session, job)
    assert (listing.source, listing.source_id, listing.raw_payload) == ("reed", "1", {"id": "1"})


async def test_rerun_updates_and_preserves_user_state(session: Session) -> None:
    await _ingest(session, "reed", [_reed()])
    (job,) = _jobs(session)
    job.status = JobStatus.shortlisted
    session.add(job)
    session.commit()

    later = T0 + timedelta(hours=6)
    run = await _ingest(session, "reed", [_reed(title="Lead Python Developer")], later)

    assert (run.new, run.merged, run.updated) == (0, 0, 1)
    (job,) = _jobs(session)
    assert job.title == "Lead Python Developer"
    assert job.status is JobStatus.shortlisted
    assert job.first_seen_at == T0 + timedelta(seconds=1)
    assert job.last_seen_at > later


async def test_same_job_on_another_board_is_merged(session: Session) -> None:
    await _ingest(session, "reed", [_reed()])
    run = await _ingest(session, "adzuna", [_adzuna()], T0 + timedelta(hours=1))

    assert (run.new, run.merged) == (0, 1)
    (job,) = _jobs(session)
    assert {(li.source, li.url) for li in _listings(session, job)} == {
        ("reed", "https://reed.example/1"),
        ("adzuna", "https://adzuna.example/a1"),
    }
    # The primary (Reed) listing's fields stay; the earlier posting date wins.
    assert job.url == "https://reed.example/1"
    assert job.description.startswith("Full description")
    assert job.posted_at == T0 - timedelta(days=3)


async def test_merge_fills_gaps_from_secondary_listing(session: Session) -> None:
    sparse = _adzuna(description="Short", salary_min=None, salary_max=None)
    await _ingest(session, "adzuna", [sparse])
    await _ingest(session, "reed", [_reed()], T0 + timedelta(hours=1))

    (job,) = _jobs(session)
    assert job.source == "adzuna"
    assert (job.salary_annual_min, job.salary_annual_max) == (75_000, 90_000)
    assert job.description.startswith("Full description")
    assert job.contract_type is ContractType.permanent


async def test_fuzzy_title_match_merges(session: Session) -> None:
    await _ingest(session, "reed", [_reed(title="Senior Python Developers")])
    run = await _ingest(session, "adzuna", [_adzuna(title="Senior Python Developer")], T0)

    assert run.merged == 1


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"title": "Python Developer"}, id="different seniority"),
        pytest.param({"location_raw": "Manchester"}, id="different city"),
        pytest.param({"company_name": "Other Fintech Ltd"}, id="different company"),
        pytest.param(
            {"title": "Lead Senior Python Developer"}, id="extra seniority word (real data)"
        ),
        pytest.param(
            {"salary_min": 130_000, "salary_max": 140_000}, id="disjoint salaries (real data)"
        ),
    ],
)
async def test_similar_but_different_jobs_are_not_merged(
    session: Session, overrides: dict[str, Any]
) -> None:
    await _ingest(session, "reed", [_reed()])
    run = await _ingest(session, "adzuna", [_adzuna(**overrides)], T0 + timedelta(hours=1))

    assert (run.new, run.merged) == (1, 0)
    assert len(_jobs(session)) == 2


async def test_agency_roles_with_the_same_title_on_one_board_stay_separate(
    session: Session,
) -> None:
    # Real Reed data: an agency posts many different roles as ".NET Developer, London".
    roles = [
        _reed(str(i), title=".NET Developer", salary_min=60_000, salary_max=70_000)
        for i in range(3)
    ]
    run = await _ingest(session, "reed", roles)

    assert (run.new, run.merged) == (3, 0)


async def test_html_entities_in_company_names_are_decoded(session: Session) -> None:
    await _ingest(session, "reed", [_reed(company_name="Searchability NS&amp;D")])

    (job,) = _jobs(session)
    assert job.company_name == "Searchability NS&D"


async def test_duplicate_within_one_batch_is_stored_once(session: Session) -> None:
    run = await _ingest(session, "reed", [_reed("1"), _reed("1")])

    assert (run.new, run.updated) == (1, 1)
    assert len(_jobs(session)) == 1


async def test_source_failure_is_recorded_not_raised(session: Session) -> None:
    run = await _ingest(session, "reed", RuntimeError("API down"))

    assert run.status is IngestStatus.failed
    assert run.errors == 1
    assert run.error_message == "RuntimeError: API down"
    assert run.finished_at is not None
    assert _jobs(session) == []


async def test_default_since(session: Session) -> None:
    assert default_since(session, "reed", T0) == T0 - DEFAULT_LOOKBACK

    run = await _ingest(session, "reed", [_reed()], T0 - timedelta(hours=6))
    assert default_since(session, "reed", T0) == run.started_at - RUN_OVERLAP
    assert default_since(session, "adzuna", T0) == T0 - DEFAULT_LOOKBACK

    await _ingest(session, "reed", RuntimeError("down"), T0 - timedelta(hours=1))
    assert default_since(session, "reed", T0) == run.started_at - RUN_OVERLAP


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("senior python developer", "senior python developer", True),
        ("senior python developers", "senior python developer", True),
        ("python developer senior", "senior python developer", True),
        ("python developer", "senior python developer", False),
        ("python developer", "java developer", False),
        ("senior software engineer edv cleared", "senior software engineer sc cleared", False),
    ],
)
def test_title_similarity(a: str, b: str, same: bool) -> None:
    assert (title_similarity(a, b) >= TITLE_MATCH_THRESHOLD) is same


@pytest.mark.parametrize(
    ("a", "b", "compatible"),
    [
        ((60_000, 70_000), (65_000, 80_000), True),
        ((60_000, 70_000), (75_000, 80_000), True),  # within 10%
        ((40_000, 45_000), (130_000, 130_000), False),
        ((None, None), (130_000, 130_000), True),
        ((None, 70_000), (65_000, None), True),
    ],
)
def test_salaries_compatible(
    a: tuple[float | None, float | None], b: tuple[float | None, float | None], compatible: bool
) -> None:
    assert salaries_compatible(a, b) is compatible
    assert salaries_compatible(b, a) is compatible


def test_seniority_words() -> None:
    assert seniority_words("lead ai software engineer") == {"lead"}
    assert seniority_words("ai software engineer") == frozenset()
    assert seniority_words("senior lead developer") == {"senior", "lead"}


async def test_partial_refetch_only_marks_listing_seen(session: Session) -> None:
    await _ingest(session, "reed", [_reed()])
    later = T0 + timedelta(hours=6)

    snippet = _reed(description="Short snippet", partial=True)
    run = await _ingest(session, "reed", [snippet], later)

    assert run.updated == 1
    (job,) = _jobs(session)
    assert job.description.startswith("Full description")  # not overwritten
    assert job.last_seen_at > later
