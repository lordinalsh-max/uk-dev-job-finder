from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

import pytest
from pydantic import BaseModel
from sqlmodel import Session, select

from jobfinder.enrichment.extract import extract_jobs, input_hash, summarise_companies
from jobfinder.enrichment.llm import (
    Completion,
    LlmService,
    Usage,
    price_for,
    spent_this_month,
)
from jobfinder.enrichment.schemas import CompanySummary, JobExtraction
from jobfinder.models import Company, IR35Status, Job, LlmCall, RemotePolicy, Seniority
from jobfinder.scoring.apply import enrich_keywords

T = TypeVar("T", bound=BaseModel)
NOW = datetime(2026, 9, 29, 12, 0, tzinfo=UTC)

EXTRACTION = JobExtraction(
    tech_stack=["Python", "k8s", "Django REST Framework", "Postgres"],
    seniority="senior",
    ir35="outside",
    visa_sponsorship="not_offered",
    years_experience_min=5,
    remote_policy="hybrid",
    office_days_per_week=2,
    key_requirements=["5+ years Python", "Kubernetes in production"],
    summary="Builds payment APIs for a fintech.",
)


class FakeLlm:
    """Returns canned results per schema and records calls."""

    def __init__(self, fail: bool = False, refuse: bool = False) -> None:
        self.prompts: list[str] = []
        self.fail = fail
        self.refuse = refuse

    async def complete(
        self, *, system: str, prompt: str, schema: type[T], max_tokens: int
    ) -> Completion[T]:
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("API down")
        usage = Usage(model="claude-opus-5-5", input_tokens=2_000, output_tokens=500)
        if self.refuse:
            return Completion(value=None, usage=usage)
        value: Any = (
            EXTRACTION
            if schema is JobExtraction
            else CompanySummary(
                summary="Makes payment software.", industry="Fintech", is_recruitment_agency=False
            )
        )
        return Completion(value=value, usage=usage)


def _service(session: Session, llm: FakeLlm, **kwargs: Any) -> LlmService:
    options: dict[str, Any] = {
        "model": "claude-opus-5-5",
        "monthly_budget_usd": 5.0,
        "max_calls": 10,
        "now": NOW,
    }
    return LlmService(session, llm, **(options | kwargs))


def _job(n: int, **fields: Any) -> Job:
    base: dict[str, Any] = {
        "source": "reed",
        "source_id": str(n),
        "url": "u",
        "title": f"Engineer {n}",
        "company_name": "Acme",
        "company_key": "acme",
        "description": f"Advert text {n}",
        "score": 90 - n,
        "first_seen_at": NOW,
        "last_seen_at": NOW,
    }
    return Job(**(base | fields))


def test_usage_cost() -> None:
    usage = Usage(
        "claude-opus-5-5",
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_read_tokens=1_000_000,
    )
    assert usage.cost_usd() == pytest.approx(4.00 + 2.00 + 0.20)
    unknown = Usage("some-future-model", input_tokens=1_000_000)
    assert unknown.cost_usd() == pytest.approx(10.00)  # costed at the priciest known rate


@pytest.mark.parametrize(
    ("model", "input_price"),
    [
        ("claude-haiku-4-5", 1.00),
        # Real API responses report dated snapshot IDs (seen in a live call).
        ("claude-haiku-4-5-20251001", 1.00),
        ("claude-opus-5-5", 4.00),
        ("claude-opus-5", 5.00),  # not confused with opus-5-5
        ("claude-opus-5-20260101", 5.00),
        ("claude-haiku-4", 10.00),  # unknown: priciest rate
    ],
)
def test_price_for_dated_ids(model: str, input_price: float) -> None:
    assert price_for(model)[0] == input_price


@pytest.mark.anyio
async def test_run_caches_and_logs_spend(session: Session) -> None:
    llm = FakeLlm()
    service = _service(session, llm)
    kwargs: dict[str, Any] = {
        "purpose": "job_extraction",
        "version": "v1",
        "system": "s",
        "prompt": "p",
        "schema": JobExtraction,
        "max_tokens": 100,
    }

    first = await service.run(**kwargs)
    second = await service.run(**kwargs)

    assert first == second == EXTRACTION
    assert len(llm.prompts) == 1  # second answer came from the cache
    call = session.exec(select(LlmCall)).one()
    assert call.cost_usd == pytest.approx(0.008 + 0.010)
    assert spent_this_month(session, NOW) == pytest.approx(0.018)
    assert spent_this_month(session, NOW + timedelta(days=31)) == 0  # new month


@pytest.mark.anyio
async def test_budget_and_call_limits(session: Session) -> None:
    session.add(LlmCall(purpose="x", model="m", cost_usd=4.99, created_at=NOW))
    session.commit()
    service = _service(session, FakeLlm())
    kwargs: dict[str, Any] = {
        "purpose": "p",
        "version": "v",
        "system": "s",
        "schema": JobExtraction,
        "max_tokens": 100,
    }

    assert await service.run(prompt="a", **kwargs) is not None  # 4.99 < 5.00
    assert await service.run(prompt="b", **kwargs) is None  # now over budget
    assert service.stopped_reason is not None
    assert "monthly budget" in service.stopped_reason

    capped = _service(session, FakeLlm(), monthly_budget_usd=100, max_calls=1)
    assert await capped.run(prompt="c", **kwargs) is not None
    assert await capped.run(prompt="d", **kwargs) is None
    assert capped.stopped_reason == "per-run limit of 1 calls reached"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("fail", "refuse", "outcome"), [(True, False, "error"), (False, True, "refused")]
)
async def test_failures_and_refusals_return_none_and_are_logged(
    session: Session, fail: bool, refuse: bool, outcome: str
) -> None:
    service = _service(session, FakeLlm(fail=fail, refuse=refuse))

    result = await service.run(
        purpose="p", version="v", system="s", prompt="x", schema=JobExtraction, max_tokens=100
    )

    assert result is None
    assert session.exec(select(LlmCall)).one().outcome == outcome
    assert service.stopped_reason is None  # keep going with the next job


@pytest.mark.anyio
async def test_extract_jobs_targets_passing_jobs_and_skips_unchanged(session: Session) -> None:
    session.add_all([_job(1), _job(2), _job(3, filtered_out=True), _job(4, description="")])
    session.commit()
    llm = FakeLlm()

    assert await extract_jobs(session, _service(session, llm)) == 2
    assert len(llm.prompts) == 2
    assert "Title: Engineer 1" in llm.prompts[0]  # best score first

    job = session.get(Job, 1)
    assert job is not None
    assert job.llm_input_hash == input_hash(job)
    assert await extract_jobs(session, _service(session, llm)) == 0  # unchanged: skipped

    job.description = "Rewritten advert"
    session.add(job)
    session.commit()
    assert await extract_jobs(session, _service(session, llm)) == 1


@pytest.mark.anyio
async def test_summarise_companies(session: Session) -> None:
    company = Company(name="Acme", key="acme", registered_name="ACME LIMITED")
    session.add(company)
    session.commit()
    session.add_all([_job(1, company_id=company.id), _job(2, company_id=company.id)])
    session.commit()
    llm = FakeLlm()

    assert await summarise_companies(session, _service(session, llm), NOW) == 1

    session.refresh(company)
    assert (company.summary, company.industry) == ("Makes payment software.", "Fintech")
    assert "Registered name: ACME LIMITED" in llm.prompts[0]
    assert "Advert excerpt 2:" in llm.prompts[0]


def test_enrich_keywords_merges_llm_extraction() -> None:
    job = _job(
        1,
        title="Software Engineer",
        description="We use Python.",
        llm_extraction=EXTRACTION.model_dump(mode="json"),
    )

    enrich_keywords(job)

    # Keyword match first, then LLM tech that the dictionary knows (aliases canonicalised).
    assert job.tech_stack == ["Python", "Kubernetes", "PostgreSQL"]
    assert job.seniority == Seniority.senior.value  # title said nothing; LLM filled it
    assert job.ir35 is IR35Status.outside
    assert job.remote_policy is RemotePolicy.hybrid


def test_keywords_win_over_llm() -> None:
    job = _job(
        1,
        title="Lead Engineer",
        description="Python. Inside IR35.",
        remote_policy=RemotePolicy.remote,
        llm_extraction=EXTRACTION.model_dump(mode="json"),
    )

    enrich_keywords(job)

    assert job.seniority == Seniority.lead.value
    assert job.ir35 is IR35Status.inside
    assert job.remote_policy is RemotePolicy.remote
