"""Find an existing Job that a newly seen listing duplicates (the same role on another board).

Tuned on real Reed data. Recruitment agencies post many *different* roles under one
generic title ("Noir: .NET Developer, London" x14 with £40k-£130k), so:
- a job never absorbs a second listing from the same source,
- seniority words must match exactly,
- known salary ranges must overlap.
"""

import re
from datetime import datetime, timedelta

from rapidfuzz import fuzz
from sqlmodel import Session, col, select

from jobfinder.models import Job, JobListing
from jobfinder.pipeline.normalise import title_key
from jobfinder.pipeline.normalised import NormalisedJob

TITLE_MATCH_THRESHOLD = 95.0
SALARY_TOLERANCE = 0.10
MATCH_WINDOW = timedelta(days=45)

_SENIORITY = re.compile(
    r"\b(?:intern|apprentice|trainee|graduate|grad|junior|jnr|mid|intermediate|senior|snr"
    r"|lead|principal|staff|head|chief|director|associate)\b"
)

SalaryRange = tuple[float | None, float | None]


def title_similarity(a: str, b: str) -> float:
    """0-100, token-sort. Token-set would score 'python developer' vs
    'senior python developer' as 100 (subset), merging different seniorities."""
    return float(fuzz.token_sort_ratio(a, b))


def seniority_words(key: str) -> frozenset[str]:
    return frozenset(_SENIORITY.findall(key))


def locations_compatible(a: str | None, b: str | None) -> bool:
    return a is None or b is None or a.casefold() == b.casefold()


def salaries_compatible(a: SalaryRange, b: SalaryRange) -> bool:
    """True unless both ranges are known and clearly disjoint."""
    a_lo, a_hi = a[0] if a[0] is not None else a[1], a[1] if a[1] is not None else a[0]
    b_lo, b_hi = b[0] if b[0] is not None else b[1], b[1] if b[1] is not None else b[0]
    if a_lo is None or a_hi is None or b_lo is None or b_hi is None:
        return True
    slack = 1 + SALARY_TOLERANCE
    return a_lo <= b_hi * slack and b_lo <= a_hi * slack


def match_score(existing: Job, job: NormalisedJob) -> float | None:
    """Title similarity if `existing` could be the same role as `job`, else None."""
    existing_key = title_key(existing.title)
    if seniority_words(existing_key) != seniority_words(job.title_key):
        return None
    if not locations_compatible(existing.location_normalised, job.location_normalised):
        return None
    if not salaries_compatible(
        (existing.salary_annual_min, existing.salary_annual_max),
        (job.salary.annual_min, job.salary.annual_max),
    ):
        return None
    score = title_similarity(existing_key, job.title_key)
    return score if score >= TITLE_MATCH_THRESHOLD else None


def find_duplicate(session: Session, job: NormalisedJob, now: datetime) -> Job | None:
    if not job.company_key:
        return None  # without a company, a title match alone is too weak

    candidates = session.exec(
        select(Job).where(
            col(Job.company_key) == job.company_key,
            col(Job.last_seen_at) >= now - MATCH_WINDOW,
        )
    ).all()
    if not candidates:
        return None

    already_listed_here = set(
        session.exec(
            select(JobListing.job_id).where(
                col(JobListing.source) == job.raw.source,
                col(JobListing.job_id).in_([c.id for c in candidates]),
            )
        ).all()
    )

    best: Job | None = None
    best_rank = (False, 0.0)
    for candidate in candidates:
        if candidate.id in already_listed_here:
            continue
        score = match_score(candidate, job)
        if score is None:
            continue
        rank = (candidate.dedupe_hash == job.dedupe_hash, score)
        if best is None or rank > best_rank:
            best, best_rank = candidate, rank
    return best
