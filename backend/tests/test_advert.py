"""Pasting the full advert for jobs that only arrived as an alert-email snippet."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from jobfinder.api.deps import get_llm_client, get_session
from jobfinder.applications.aids import requirements, tidy_pasted_advert
from jobfinder.core.config import get_settings
from jobfinder.main import app
from jobfinder.models import Job, JobListing
from jobfinder.pipeline.normalised import normalise_job
from jobfinder.pipeline.store import store_jobs
from jobfinder.scoring.apply import rescore_jobs
from jobfinder.scoring.preferences import Preferences, save_preferences
from jobfinder.sources.base import RawJob
from tests.conftest import FakeGeocoder
from tests.test_llm import FakeLlm

NOW = datetime.now(UTC)
ELLIPSIS = chr(0x2026)
SNIPPET = "London (Hybrid) - Actively recruiting"
ADVERT = """About the job
We build payment APIs.

Requirements:
- 5+ years of Python
- Kubernetes in production
- PostgreSQL

Show less"""


def _linkedin_job(session: Session) -> Job:
    job = Job(
        source="linkedin",
        source_id="4012345678",
        url="https://www.linkedin.com/jobs/view/4012345678/",
        title="Backend Engineer",
        company_name="Acme Payments",
        description=SNIPPET,
        first_seen_at=NOW - timedelta(days=1),
        last_seen_at=NOW,
        cover_letter_plan={"opening": "old", "points": [], "gaps": [], "questions_to_ask": []},
    )
    session.add(job)
    session.commit()
    assert job.id is not None
    session.add(
        JobListing(
            job_id=job.id,
            source="linkedin",
            source_id=job.source_id,
            url=job.url,
            first_seen_at=job.first_seen_at,
            last_seen_at=NOW,
        )
    )
    save_preferences(session, Preferences(must_have_tech=["Python"]), NOW)
    rescore_jobs(session, Preferences(must_have_tech=["Python"]), NOW)
    return job


@pytest.fixture
def llm() -> FakeLlm:
    return FakeLlm()


@pytest.fixture
def client(session: Session) -> Iterator[TestClient]:
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_llm_client] = lambda: None
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_tidy_pasted_advert() -> None:
    messy = (
        f"Line one  \r\nLine two\r\n\r\n\r\n\r\nSkills\n{ELLIPSIS} more\nSee more\n  Show less  \n"
    )
    assert tidy_pasted_advert(messy) == "Line one\nLine two\n\nSkills"


def test_pasting_feeds_scoring_and_aids(client: TestClient, session: Session) -> None:
    job = _linkedin_job(session)
    assert requirements(job)[1] == "none"
    score_before = job.score

    detail = client.put(f"/jobs/{job.id}/advert", json={"text": ADVERT}).json()

    assert detail["description"].endswith("- PostgreSQL")  # "Show less" dropped
    assert detail["description_pasted"] is True
    assert detail["notice"] is None
    assert {"Python", "Kubernetes", "PostgreSQL"} <= set(detail["tech_stack"])
    assert any(span["tech"] == "Python" for span in detail["tech_spans"])
    assert detail["score"] != score_before

    session.refresh(job)
    assert job.description == SNIPPET  # the source's text is kept
    assert job.cover_letter_plan is None  # built from the old text
    reqs, source = requirements(job)
    assert source == "advert"
    assert [r.text for r in reqs] == [
        "5+ years of Python",
        "Kubernetes in production",
        "PostgreSQL",
    ]

    aids = client.get(f"/jobs/{job.id}/aids").json()
    assert next(r["text"] for r in aids["requirements"]) == "5+ years of Python"


def test_revert_goes_back_to_the_snippet(client: TestClient, session: Session) -> None:
    job = _linkedin_job(session)
    client.put(f"/jobs/{job.id}/advert", json={"text": ADVERT})

    detail = client.delete(f"/jobs/{job.id}/advert").json()

    assert (detail["description"], detail["description_pasted"]) == (SNIPPET, False)
    assert "Kubernetes" not in detail["tech_stack"]


def test_pasting_runs_llm_extraction_once(
    client: TestClient, session: Session, llm: FakeLlm
) -> None:
    app.dependency_overrides[get_llm_client] = lambda: llm
    job = _linkedin_job(session)

    detail = client.put(f"/jobs/{job.id}/advert", json={"text": ADVERT}).json()

    assert len(llm.prompts) == 1
    assert "5+ years of Python" in llm.prompts[0]  # the pasted text, not the snippet
    assert detail["extraction"]["summary"] == "Builds payment APIs for a fintech."
    assert detail["seniority"] == "senior"  # filled from the extraction, then rescored

    client.put(f"/jobs/{job.id}/advert", json={"text": ADVERT})
    assert len(llm.prompts) == 1  # same text: cached, no second call


def test_llm_budget_reached_still_saves(
    client: TestClient, session: Session, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MONTHLY_BUDGET_USD", "0")
    get_settings.cache_clear()
    app.dependency_overrides[get_llm_client] = lambda: llm
    job = _linkedin_job(session)
    try:
        detail = client.put(f"/jobs/{job.id}/advert", json={"text": ADVERT}).json()
    finally:
        get_settings.cache_clear()

    assert detail["description_pasted"] is True
    assert "budget" in detail["notice"]
    assert llm.prompts == []


@pytest.mark.parametrize("text", ["", "   \n  "])
def test_empty_paste_is_rejected(client: TestClient, session: Session, text: str) -> None:
    job = _linkedin_job(session)
    assert client.put(f"/jobs/{job.id}/advert", json={"text": text}).status_code == 422


def test_unknown_job(client: TestClient) -> None:
    assert client.put("/jobs/999/advert", json={"text": "x"}).status_code == 404
    assert client.delete("/jobs/999/advert").status_code == 404


def test_search_finds_pasted_text(client: TestClient, session: Session) -> None:
    job = _linkedin_job(session)
    client.put(f"/jobs/{job.id}/advert", json={"text": ADVERT})
    found = client.get("/jobs", params={"q": "payment APIs", "include_filtered": True}).json()
    assert [j["id"] for j in found["items"]] == [job.id]


@pytest.mark.anyio
async def test_new_alert_sightings_never_overwrite_the_paste(session: Session) -> None:
    job = _linkedin_job(session)
    job.pasted_description = ADVERT
    session.add(job)
    session.commit()

    raw: dict[str, Any] = {
        "source": "linkedin",
        "source_id": job.source_id,
        "url": job.url,
        "title": job.title,
        "company_name": job.company_name,
        "description": "New snippet - Be an early applicant",
    }
    normalised = await normalise_job(RawJob(**raw), FakeGeocoder())
    store_jobs(session, [normalised], NOW + timedelta(days=1))

    session.refresh(job)
    assert job.description == "New snippet - Be an early applicant"
    assert job.pasted_description == ADVERT
    assert job.advert_text == ADVERT
