"""Enrich and score stored jobs. Run after every ingest and whenever preferences change."""

from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, select

from jobfinder.enrichment.keywords import detect_ir35, detect_seniority, detect_tech
from jobfinder.models import Job
from jobfinder.scoring.preferences import Preferences
from jobfinder.scoring.score import JobFeatures, score_job


@dataclass(frozen=True)
class RescoreResult:
    scored: int
    passed: int


def enrich_keywords(job: Job) -> None:
    """Re-derive keyword fields from stored text. Cheap, so dictionary changes apply to old jobs."""
    text = f"{job.title}\n{job.description}"
    job.tech_stack = detect_tech(text)
    seniority = detect_seniority(job.title)
    job.seniority = seniority.value if seniority else None
    job.ir35 = detect_ir35(text)


def rescore_jobs(session: Session, prefs: Preferences, now: datetime) -> RescoreResult:
    scored = passed = 0
    for job in session.exec(select(Job)).all():
        enrich_keywords(job)
        result = score_job(JobFeatures.from_job(job), prefs, now)
        job.score = result.total
        job.score_breakdown = result.breakdown()
        job.filtered_out = not result.passed
        session.add(job)
        scored += 1
        passed += result.passed
    session.commit()
    return RescoreResult(scored=scored, passed=passed)
