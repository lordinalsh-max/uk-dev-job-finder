import asyncio
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel

from jobfinder.api.deps import get_geocoder, get_session
from jobfinder.core.config import get_settings
from jobfinder.core.db import create_db_engine
from jobfinder.main import app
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
from jobfinder.pipeline import runner
from jobfinder.scoring.apply import rescore_jobs
from jobfinder.scoring.preferences import Preferences
from tests.conftest import FakeGeocoder

NOW = datetime.now(UTC)


def _job(n: int, **fields: Any) -> Job:
    base: dict[str, Any] = {
        "source": "reed",
        "source_id": str(n),
        "url": f"https://reed.example/{n}",
        "title": f"Python Developer {n}",
        "company_name": f"Company {n}",
        "location_normalised": "London",
        "latitude": 51.5,
        "longitude": -0.12,
        "remote_policy": RemotePolicy.hybrid,
        "salary_min": 60_000,
        "salary_max": 70_000,
        "salary_period": SalaryPeriod.annual,
        "salary_annual_min": 60_000,
        "salary_annual_max": 70_000,
        "contract_type": ContractType.permanent,
        "description": "Python, AWS and PostgreSQL.",
        "posted_at": NOW - timedelta(days=n),
        "first_seen_at": NOW - timedelta(days=n),
        "last_seen_at": NOW,
    }
    return Job(**(base | fields))


@pytest.fixture
def client(session: Session) -> Iterator[TestClient]:
    async def fake_geocoder() -> Any:
        yield FakeGeocoder()

    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_geocoder] = fake_geocoder
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def seeded(session: Session) -> Session:
    jobs = [
        _job(1),
        _job(2, title="Senior Go Engineer", description="Go and GCP", remote_policy="remote"),
        _job(
            3,
            title="PHP Developer",
            description="PHP",
            salary_annual_max=40_000,
            salary_annual_min=35_000,
        ),
        _job(
            4,
            title="Java Developer",
            description="Java",
            remote_policy="onsite",
            location_normalised="Leeds",
            latitude=53.8,
            longitude=-1.55,
        ),
    ]
    session.add_all(jobs)
    session.commit()
    for job in jobs:
        assert job.id is not None
        session.add(
            JobListing(
                job_id=job.id,
                source=job.source,
                source_id=job.source_id,
                url=job.url,
                first_seen_at=job.first_seen_at,
                last_seen_at=job.last_seen_at,
            )
        )
    first = jobs[0]
    assert first.id is not None
    session.add(
        JobListing(
            job_id=first.id,
            source="adzuna",
            source_id="a1",
            url="https://adzuna.example/a1",
            first_seen_at=NOW,
            last_seen_at=NOW,
        )
    )
    session.commit()
    prefs = Preferences.model_validate(
        {
            "locations": [{"name": "London", "latitude": 51.5, "longitude": -0.12}],
            "salary_floor": 50_000,
            "must_have_tech": ["Python"],
        }
    )
    rescore_jobs(session, prefs, NOW)
    return session


def _titles(response: Any) -> list[str]:
    return [item["title"] for item in response.json()["items"]]


def test_list_jobs_sorted_by_score_excluding_filtered(client: TestClient, seeded: Session) -> None:
    response = client.get("/jobs")

    assert response.status_code == 200
    body = response.json()
    # PHP is below the salary floor and Leeds onsite is out of range.
    assert body["total"] == 2
    assert _titles(response) == ["Python Developer 1", "Senior Go Engineer"]
    first = body["items"][0]
    assert first["sources"] == ["reed", "adzuna"]
    assert first["salary"]["annual_max"] == 70_000
    assert first["tech_stack"] == ["Python", "PostgreSQL", "AWS"]


@pytest.mark.parametrize(
    ("params", "titles"),
    [
        (
            {"include_filtered": True, "sort": "posted"},
            ["Python Developer 1", "Senior Go Engineer", "PHP Developer", "Java Developer"],
        ),
        ({"remote": "remote"}, ["Senior Go Engineer"]),
        ({"source": "adzuna"}, ["Python Developer 1"]),
        ({"q": "golang"}, []),
        ({"q": "gcp"}, ["Senior Go Engineer"]),
        (
            {"include_filtered": True, "min_salary": 65_000, "sort": "posted"},
            ["Python Developer 1", "Senior Go Engineer", "Java Developer"],
        ),
        ({"include_filtered": True, "q": "100%"}, []),  # LIKE wildcards are escaped
    ],
)
def test_list_jobs_filters(
    client: TestClient, seeded: Session, params: dict[str, Any], titles: list[str]
) -> None:
    assert _titles(client.get("/jobs", params=params)) == titles


def test_list_jobs_pagination(client: TestClient, seeded: Session) -> None:
    page = client.get("/jobs", params={"include_filtered": True, "limit": 3, "offset": 3}).json()
    assert (page["total"], len(page["items"]), page["offset"]) == (4, 1, 3)


def test_list_jobs_validates_params(client: TestClient) -> None:
    assert client.get("/jobs", params={"limit": 0}).status_code == 422
    assert client.get("/jobs", params={"sort": "random"}).status_code == 422


def test_get_job_detail(client: TestClient, seeded: Session) -> None:
    response = client.get("/jobs/1")

    assert response.status_code == 200
    job = response.json()
    assert job["description"] == "Python, AWS and PostgreSQL."
    assert [listing["source"] for listing in job["listings"]] == ["reed", "adzuna"]
    breakdown = job["score_breakdown"]
    assert breakdown["passed"] is True
    assert set(breakdown["factors"]) == {"tech", "salary", "commute", "recency", "remote"}
    assert client.get("/jobs/999").status_code == 404


def test_update_job_status_and_notes(client: TestClient, seeded: Session) -> None:
    response = client.patch("/jobs/1", json={"status": "shortlisted", "notes": "Apply Friday"})

    assert response.status_code == 200
    assert (response.json()["status"], response.json()["notes"]) == ("shortlisted", "Apply Friday")
    assert client.get("/jobs", params={"status": "shortlisted"}).json()["total"] == 1
    assert client.patch("/jobs/1", json={"status": "bogus"}).status_code == 422
    assert client.patch("/jobs/999", json={"status": "dismissed"}).status_code == 404


def test_preferences_round_trip_rescores(client: TestClient, seeded: Session) -> None:
    assert client.get("/preferences").json()["salary_floor"] is None  # nothing saved yet

    saved = client.put(
        "/preferences",
        json={"locations": [{"name": "Leeds", "max_commute_miles": 10}], "salary_floor": 30_000},
    )

    assert saved.status_code == 200
    # Only the remote job and the Leeds job pass: the other two are in London.
    assert saved.json() == {"scored": 4, "passed": 2, "unknown_tech": []}
    stored = client.get("/preferences").json()
    assert stored["locations"][0]["latitude"] == pytest.approx(53.79648)
    job = seeded.get(Job, 4)
    assert job is not None
    assert job.filtered_out is False


def test_put_preferences_rejects_unknown_location(client: TestClient) -> None:
    response = client.put("/preferences", json={"locations": [{"name": "Atlantis"}]})
    assert response.status_code == 422
    assert "Atlantis" in response.json()["detail"]


def test_preview_does_not_save(client: TestClient, seeded: Session) -> None:
    response = client.post("/preferences/preview", json={"salary_floor": 65_000})

    assert response.json() == {
        "total": 4,
        "passed": 3,
        "currently_passing": 2,  # under the saved (seeded) preferences
        "unknown_tech": [],
    }
    assert client.get("/preferences").json()["salary_floor"] is None


def test_ingest_runs_and_conflict(
    client: TestClient, seeded: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded.add(
        IngestRun(
            source="reed",
            trigger="cli",
            status=IngestStatus.succeeded,
            started_at=NOW,
            fetched=5,
            new=3,
        )
    )
    seeded.commit()

    runs = client.get("/ingest/runs").json()
    assert runs["running"] is False
    assert runs["runs"][0]["new"] == 3

    assert client.post("/ingest/run", json={"sources": ["monster"]}).status_code == 422

    asyncio.run(runner.ingest_lock.acquire())
    try:
        assert client.post("/ingest/run", json={}).status_code == 409
        assert client.get("/ingest/runs").json()["running"] is True
    finally:
        runner.ingest_lock.release()


def test_ingest_run_starts_background_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    async def fake_ingest_sources(*args: Any, **kwargs: Any) -> None:
        calls.append(args[3])

    monkeypatch.setattr("jobfinder.api.ingest.ingest_sources", fake_ingest_sources)
    engine = create_db_engine("sqlite://", poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr("jobfinder.api.ingest.get_engine", lambda: engine)

    response = client.post("/ingest/run", json={"sources": ["reed"]})

    assert response.status_code == 202
    assert response.json() == {"sources": ["reed"]}
    deadline = time.monotonic() + 5
    while runner.ingest_lock.locked() and time.monotonic() < deadline:
        time.sleep(0.01)  # the task runs on the TestClient's event loop thread
    assert calls == [["reed"]]
    assert not runner.ingest_lock.locked()


def test_stats(client: TestClient, seeded: Session) -> None:
    job = seeded.get(Job, 2)
    assert job is not None
    job.status = JobStatus.applied
    seeded.add(job)
    seeded.commit()

    stats = client.get("/stats").json()

    assert (stats["total_jobs"], stats["passing_jobs"]) == (4, 2)
    assert sum(day["count"] for day in stats["new_per_day"]) == 4
    assert {s["name"]: s["count"] for s in stats["per_source"]} == {"reed": 4, "adzuna": 1}
    assert {s["name"]: s["count"] for s in stats["status_counts"]} == {"new": 3, "applied": 1}


def test_job_detail_includes_tech_spans(client: TestClient, seeded: Session) -> None:
    job = client.get("/jobs/1").json()
    text = job["description"]
    assert [(s["tech"], text[s["start"] : s["end"]]) for s in job["tech_spans"]] == [
        ("Python", "Python"),
        ("AWS", "AWS"),
        ("PostgreSQL", "PostgreSQL"),
    ]


# --- Tracker and aids (Phase 8) -------------------------------------------------------------


def test_dashboard_shortlist_puts_job_on_tracker(client: TestClient, seeded: Session) -> None:
    client.patch("/jobs/1", json={"status": "shortlisted"})

    cards = client.get("/applications").json()
    assert [(c["job"]["id"], c["application"]["status"]) for c in cards] == [(1, "shortlisted")]
    assert client.get("/jobs/1").json()["application"]["status"] == "shortlisted"

    client.patch("/jobs/1", json={"status": "new"})
    assert client.get("/applications").json() == []


def test_tracker_workflow(client: TestClient, seeded: Session) -> None:
    created = client.post("/applications", json={"job_id": 2})
    assert created.status_code == 201
    app_id = created.json()["application"]["id"]
    assert client.post("/applications", json={"job_id": 2}).json()["application"]["id"] == app_id

    moved = client.patch(
        f"/applications/{app_id}",
        json={
            "status": "applied",
            "cv_version": "cv-python-v3",
            "next_action": "Chase recruiter",
            "next_action_on": "2026-10-08",
        },
    ).json()
    app = moved["application"]
    assert (app["status"], app["cv_version"], app["next_action"], app["next_action_on"]) == (
        "applied",
        "cv-python-v3",
        "Chase recruiter",
        "2026-10-08",
    )
    assert app["applied_at"] is not None
    assert [e["to_status"] for e in app["events"]] == ["shortlisted", "applied"]
    assert moved["job"]["status"] == "applied"

    cleared = client.patch(f"/applications/{app_id}", json={"clear_next_action": True}).json()
    assert cleared["application"]["next_action"] is None

    assert client.patch(f"/applications/{app_id}", json={"status": "new"}).status_code == 422
    assert client.patch("/applications/999", json={"status": "offer"}).status_code == 404
    assert client.post("/applications", json={"job_id": 999}).status_code == 404

    funnel = {s["name"]: s["count"] for s in client.get("/stats").json()["application_funnel"]}
    assert funnel == {
        "shortlisted": 0,
        "applied": 1,
        "interviewing": 0,
        "offer": 0,
        "rejected": 0,
        "withdrawn": 0,
    }


def test_aids_and_requirement_checks(client: TestClient, seeded: Session) -> None:
    job = seeded.get(Job, 1)
    assert job is not None
    job.description = "What you'll need:\n• 5+ years of Python\n• AWS experience"
    seeded.add(job)
    seeded.commit()

    aids = client.get("/jobs/1/aids").json()
    assert aids["requirements_source"] == "advert"
    assert [r["text"] for r in aids["requirements"]] == ["5+ years of Python", "AWS experience"]
    assert (aids["llm_available"], aids["profile_set"], aids["plan"]) == (False, False, None)

    ticked = client.put(
        "/jobs/1/requirement-checks", json={"checks": {"5+ years of Python": True}}
    ).json()
    assert [r["met"] for r in ticked["requirements"]] == [True, False]
    assert any(p["kind"] == "gap" and "AWS experience" in p["text"] for p in ticked["pointers"])


def test_cover_letter_plan_needs_llm(client: TestClient, seeded: Session) -> None:
    response = client.post("/jobs/1/cover-letter-plan")
    assert response.status_code == 409
    assert "ENABLE_LLM" in response.json()["detail"]


def test_features_reports_configuration_without_calling_anything(client: TestClient) -> None:
    features = client.get("/features").json()
    # conftest blanks every key, so nothing is configured.
    assert features == {
        "sources": [],
        "companies_house": False,
        "llm": False,
        "notifications": False,
        "scheduler": False,
    }


def test_preview_flags_unknown_tech_and_lists_known(client: TestClient, seeded: Session) -> None:
    preview = client.post(
        "/preferences/preview", json={"must_have_tech": ["python", "k8s", "Fortran77"]}
    ).json()
    assert preview["unknown_tech"] == ["Fortran77"]  # aliases are fine

    names = client.get("/preferences/tech").json()["names"]
    assert {"Python", "Kubernetes", "AWS"} <= set(names)
    assert names == sorted(names, key=str.lower)


def test_system_status_reports_source_health(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setenv("REED_API_KEY", "key")
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    monkeypatch.setenv("COMPANIES_HOUSE_API_KEY", "too-short")
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    get_settings.cache_clear()
    for hours_ago, source, status in [
        (30, "reed", IngestStatus.succeeded),
        (5, "reed", IngestStatus.succeeded),
        (20, "adzuna", IngestStatus.succeeded),
        (10, "adzuna", IngestStatus.failed),
        (1, "adzuna", IngestStatus.failed),
    ]:
        session.add(
            IngestRun(
                source=source,
                trigger="scheduler",
                status=status,
                started_at=NOW - timedelta(hours=hours_ago),
                new=2,
                error_message="HTTPStatusError: 503" if status is IngestStatus.failed else None,
            )
        )
    session.commit()
    try:
        status = client.get("/system/status").json()
    finally:
        get_settings.cache_clear()

    sources = {s["name"]: s for s in status["sources"]}
    assert sources["reed"]["state"] == "ok"
    assert sources["reed"]["runs_7d"] == 2
    adzuna = sources["adzuna"]
    assert (adzuna["state"], adzuna["consecutive_failures"]) == ("backing_off", 2)
    assert adzuna["last_error"] == "HTTPStatusError: 503"
    assert adzuna["backoff_until"] is not None
    assert sources["email"] == sources["email"] | {
        "state": "not_configured",
        "problem": "IMAP_HOST is not set",
    }
    assert "36" in status["companies_house"]["key_warning"]
    assert "too-short" not in str(status)  # never echo a key
    assert status["backups"]["count"] == 0


def test_validate_fills_defaults_without_saving(client: TestClient) -> None:
    response = client.post("/preferences/validate", json={"must_have_tech": ["golang"]})
    body = response.json()
    assert body["must_have_tech"] == ["Go"]
    assert body["weights"]["tech"] == 35
    assert body["searches"][0]["name"] == "default"
    assert client.get("/preferences").json()["must_have_tech"] == []

    bad = client.post("/preferences/validate", json={"salary_floor": -1, "typo": True})
    assert bad.status_code == 422
