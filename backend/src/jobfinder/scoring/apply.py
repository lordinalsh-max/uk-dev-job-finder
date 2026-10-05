"""Enrich and score stored jobs. Run after every ingest and whenever preferences change."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, select

from jobfinder.enrichment.keywords import (
    canonical_tech,
    detect_ir35,
    detect_seniority,
    detect_tech,
)
from jobfinder.enrichment.schemas import JobExtraction
from jobfinder.models import IR35Status, Job, RemotePolicy, Seniority
from jobfinder.pipeline.location import Geocoder
from jobfinder.scoring.preferences import Preferences, geocode_locations, save_preferences
from jobfinder.scoring.score import JobFeatures, score_job


@dataclass(frozen=True)
class RescoreResult:
    scored: int
    passed: int


def enrich_keywords(job: Job) -> None:
    """Re-derive keyword fields from stored text, then fill gaps from the LLM extraction.

    Cheap, so dictionary changes apply to old jobs. Keyword matches win where both have an
    answer: they're deterministic, and the title is the most reliable signal for seniority.
    """
    text = f"{job.title}\n{job.advert_text}"
    tech = detect_tech(text)
    seniority = detect_seniority(job.title)
    ir35 = detect_ir35(text)

    llm = JobExtraction.model_validate(job.llm_extraction) if job.llm_extraction else None
    if llm is not None:
        # Only tech the dictionary knows, so names stay canonical for matching.
        for name in llm.tech_stack:
            canonical = canonical_tech(name)
            if canonical and canonical not in tech:
                tech.append(canonical)
        if seniority is None and llm.seniority != "unknown":
            seniority = Seniority(llm.seniority)
        if ir35 is IR35Status.unknown:
            ir35 = IR35Status(llm.ir35)
        if job.remote_policy is RemotePolicy.unknown and llm.remote_policy != "unknown":
            job.remote_policy = RemotePolicy(llm.remote_policy)

    job.tech_stack = tech
    job.seniority = seniority.value if seniority else None
    job.ir35 = ir35


def preview(jobs: Iterable[Job], prefs: Preferences, now: datetime) -> RescoreResult:
    """How many stored jobs would pass `prefs`, without saving anything."""
    scored = passed = 0
    for job in jobs:
        scored += 1
        passed += score_job(JobFeatures.from_job(job), prefs, now).passed
    return RescoreResult(scored=scored, passed=passed)


async def update_preferences(
    session: Session, prefs: Preferences, geocoder: Geocoder, now: datetime
) -> tuple[Preferences, RescoreResult]:
    """Geocode new locations, save, and rescore every job. Raises ValueError for unknown places."""
    located = await geocode_locations(prefs, geocoder)
    save_preferences(session, located, now)
    return located, rescore_jobs(session, located, now)


def rescore_job(job: Job, prefs: Preferences, now: datetime) -> bool:
    """Re-derive keyword fields and score one job. Returns whether it passes. No commit."""
    enrich_keywords(job)
    result = score_job(JobFeatures.from_job(job), prefs, now)
    job.score = result.total
    job.score_breakdown = result.breakdown()
    job.filtered_out = not result.passed
    return result.passed


def rescore_jobs(session: Session, prefs: Preferences, now: datetime) -> RescoreResult:
    scored = passed = 0
    for job in session.exec(select(Job)).all():
        passed += rescore_job(job, prefs, now)
        session.add(job)
        scored += 1
    session.commit()
    return RescoreResult(scored=scored, passed=passed)
