"""Pure job scoring: hard filters, then a weighted 0-100 soft score with a per-factor breakdown.

Conventions:
- A factor the user hasn't configured (no tech preferences, no locations, no salary
  floor/target) returns None and drops out of the weighted average.
- A factor that is configured but the job lacks data for (no salary, unknown location or
  posting date) scores a neutral value, so missing data neither wins nor loses outright.
- Hard filters only act on known facts. Unknown seniority, salary, location or contract
  type never excludes a job, unless the user removed "unknown" from an accepted list.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from jobfinder.core.geo import distance_miles
from jobfinder.models import ContractType, Job, RemotePolicy, SalaryPeriod, Seniority
from jobfinder.pipeline.normalise import company_key
from jobfinder.scoring.preferences import Preferences


@dataclass(frozen=True)
class JobFeatures:
    title: str
    company_name: str
    description: str
    tech_stack: frozenset[str]
    seniority: Seniority | None
    remote_policy: RemotePolicy
    contract_type: ContractType
    location: str | None
    latitude: float | None
    longitude: float | None
    salary_period: SalaryPeriod
    salary_min: float | None
    salary_max: float | None
    salary_annual_min: float | None
    salary_annual_max: float | None
    posted_at: datetime | None

    @classmethod
    def from_job(cls, job: Job) -> "JobFeatures":
        return cls(
            title=job.title,
            company_name=job.company_name,
            description=job.advert_text,
            tech_stack=frozenset(job.tech_stack),
            seniority=Seniority(job.seniority) if job.seniority else None,
            remote_policy=job.remote_policy,
            contract_type=job.contract_type,
            location=job.location_normalised,
            latitude=job.latitude,
            longitude=job.longitude,
            salary_period=job.salary_period,
            salary_min=job.salary_min,
            salary_max=job.salary_max,
            salary_annual_min=job.salary_annual_min,
            salary_annual_max=job.salary_annual_max,
            posted_at=job.posted_at or job.first_seen_at,
        )


@dataclass(frozen=True)
class Factor:
    score: float  # 0..1
    detail: str


@dataclass(frozen=True)
class ScoreResult:
    total: float  # 0..100
    excluded_by: tuple[str, ...]
    factors: dict[str, Factor]
    weights: dict[str, float]

    @property
    def passed(self) -> bool:
        return not self.excluded_by

    def breakdown(self) -> dict[str, Any]:
        """JSON stored on Job.score_breakdown, so the UI can explain the score."""
        total_weight = sum(self.weights[name] for name in self.factors)
        return {
            "total": self.total,
            "passed": self.passed,
            "excluded_by": list(self.excluded_by),
            "factors": {
                name: {
                    "score": round(factor.score, 3),
                    "weight": self.weights[name],
                    "points": round(100 * self.weights[name] * factor.score / total_weight, 1)
                    if total_weight
                    else 0.0,
                    "detail": factor.detail,
                }
                for name, factor in self.factors.items()
            },
        }


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _money(amount: float) -> str:
    return f"£{amount / 1000:.0f}k" if amount >= 10_000 else f"£{amount:,.0f}"


def _annual_midpoint(job: JobFeatures) -> float | None:
    values = [v for v in (job.salary_annual_min, job.salary_annual_max) if v is not None]
    return sum(values) / len(values) if values else None


_NO_ELIGIBLE_LOCATION = ("", math.inf, math.inf)


def _nearest_location(job: JobFeatures, prefs: Preferences) -> tuple[str, float, float] | None:
    """(name, distance, distance / radius) for the preferred location that fits best.

    None if the job's location is unknown. `_NO_ELIGIBLE_LOCATION` if no preferred location
    accepts the job's work pattern (for example an onsite job when London is hybrid-only).
    """
    if job.latitude is None or job.longitude is None:
        return None
    best = _NO_ELIGIBLE_LOCATION
    for location in prefs.locations:
        if location.latitude is None or location.longitude is None:
            continue
        if not location.accepts(job.remote_policy):
            continue
        distance = distance_miles(
            job.latitude, job.longitude, location.latitude, location.longitude
        )
        ratio = distance / location.max_commute_miles
        if ratio < best[2]:
            best = (location.name, distance, ratio)
    return best


def _location_label(job: JobFeatures, nearest: tuple[str, float, float]) -> str:
    name, distance, _ = nearest
    if nearest is _NO_ELIGIBLE_LOCATION:
        return f"no preferred location takes {job.remote_policy} roles"
    return f"{distance:.0f} miles from {name}"


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.I) is not None


# --- Hard filters -------------------------------------------------------------------------


def _salary_floor_reason(job: JobFeatures, prefs: Preferences) -> str | None:
    """Compare the best stated pay with the floor. Day rates use day_rate_floor when set."""
    if job.salary_period is SalaryPeriod.daily and prefs.day_rate_floor is not None:
        best_day = job.salary_max if job.salary_max is not None else job.salary_min
        if best_day is not None and best_day < prefs.day_rate_floor:
            return f"day rate {_money(best_day)} below floor {_money(prefs.day_rate_floor)}"
        return None
    best = job.salary_annual_max if job.salary_annual_max is not None else job.salary_annual_min
    if prefs.salary_floor is not None and best is not None and best < prefs.salary_floor:
        return f"salary {_money(best)} below floor {_money(prefs.salary_floor)}"
    return None


def hard_filter_reasons(job: JobFeatures, prefs: Preferences) -> list[str]:
    reasons: list[str] = []

    excluded = {company_key(name): name for name in prefs.excluded_companies}
    if company_key(job.company_name) in excluded:
        reasons.append(f"excluded company: {excluded[company_key(job.company_name)]}")

    for keyword in prefs.excluded_title_keywords:
        if _contains_phrase(job.title, keyword):
            reasons.append(f"title contains '{keyword}'")
    for phrase in prefs.excluded_phrases:
        if _contains_phrase(f"{job.title}\n{job.description}", phrase):
            reasons.append(f"mentions '{phrase}'")

    if job.seniority is not None:
        low, high = prefs.seniority_min, prefs.seniority_max
        if (low is not None and job.seniority.rank < low.rank) or (
            high is not None and job.seniority.rank > high.rank
        ):
            reasons.append(f"seniority '{job.seniority}' outside {low or 'any'}-{high or 'any'}")

    if job.remote_policy not in prefs.accepted_remote_policies:
        reasons.append(f"{job.remote_policy} roles not accepted")
    if job.contract_type not in prefs.accepted_contract_types:
        reasons.append(f"{job.contract_type} contracts not accepted")

    salary_reason = _salary_floor_reason(job, prefs)
    if salary_reason:
        reasons.append(salary_reason)

    if prefs.locations and job.remote_policy is not RemotePolicy.remote:
        nearest = _nearest_location(job, prefs)
        if nearest is _NO_ELIGIBLE_LOCATION:
            reasons.append(_location_label(job, nearest))
        elif nearest is not None and nearest[2] > 1:
            reasons.append(f"{_location_label(job, nearest)}, beyond commute range")

    return reasons


# --- Soft factors --------------------------------------------------------------------------


def tech_factor(job: JobFeatures, prefs: Preferences) -> Factor | None:
    must, nice, avoid = prefs.must_have_tech, prefs.nice_to_have_tech, prefs.avoid_tech
    if not (must or nice or avoid):
        return None
    parts: list[tuple[float, float]] = []  # (weight, fraction matched)
    details: list[str] = []
    if must:
        hits = [t for t in must if t in job.tech_stack]
        parts.append((0.7, len(hits) / len(must)))
        details.append(
            f"must-have {len(hits)}/{len(must)}" + (f" ({', '.join(hits)})" if hits else "")
        )
    if nice:
        hits = [t for t in nice if t in job.tech_stack]
        parts.append((0.3, len(hits) / len(nice)))
        details.append(f"nice {len(hits)}/{len(nice)}" + (f" ({', '.join(hits)})" if hits else ""))
    base = sum(w * f for w, f in parts) / sum(w for w, _ in parts) if parts else 1.0
    avoided = [t for t in avoid if t in job.tech_stack]
    if avoided:
        details.append(f"avoid: {', '.join(avoided)}")
    return Factor(_clamp(base - 0.25 * len(avoided)), "; ".join(details))


def salary_factor(job: JobFeatures, prefs: Preferences) -> Factor | None:
    if prefs.salary_floor is None and prefs.salary_target is None:
        return None
    value = _annual_midpoint(job)
    if value is None:
        return Factor(prefs.unknown_salary_score, "no salary stated")
    floor = prefs.salary_floor or 0.0
    target = prefs.salary_target if prefs.salary_target is not None else floor * 1.5
    score = 1.0 if target <= floor else _clamp((value - floor) / (target - floor))
    period = (
        ""
        if job.salary_period is SalaryPeriod.annual
        else f" ({job.salary_period} rate annualised)"
    )
    return Factor(
        score, f"{_money(value)} vs floor {_money(floor)}, target {_money(target)}{period}"
    )


def commute_factor(job: JobFeatures, prefs: Preferences) -> Factor | None:
    if not prefs.locations:
        return None
    if job.remote_policy is RemotePolicy.remote:
        return Factor(1.0, "remote")
    nearest = _nearest_location(job, prefs)
    if nearest is None:
        return Factor(prefs.unknown_location_score, f"location unknown ({job.location or 'none'})")
    label, ratio = _location_label(job, nearest), nearest[2]
    if job.remote_policy is RemotePolicy.hybrid:
        return Factor(_clamp(1 - ratio / 2), f"{label} (hybrid)")
    return Factor(_clamp(1 - ratio), label)


def recency_factor(job: JobFeatures, prefs: Preferences, now: datetime) -> Factor:
    if job.posted_at is None:
        return Factor(0.5, "posting date unknown")
    age_days = max(0.0, (now - job.posted_at).total_seconds() / 86400)
    score = 0.5 ** (age_days / prefs.recency_half_life_days)
    return Factor(score, f"posted {_age_label(age_days)}")


def _age_label(age_days: float) -> str:
    """Whole days elapsed, matching the frontend's formatAge."""
    days = int(age_days)
    if days == 0:
        return "today"
    if days == 1:
        return "yesterday"
    return f"{days} days ago"


def remote_factor(job: JobFeatures, prefs: Preferences) -> Factor:
    score = prefs.remote_scores.get(job.remote_policy, 0.5)
    return Factor(_clamp(score), str(job.remote_policy))


def score_job(job: JobFeatures, prefs: Preferences, now: datetime) -> ScoreResult:
    weights = prefs.weights.model_dump()
    computed: dict[str, Callable[[], Factor | None]] = {
        "tech": lambda: tech_factor(job, prefs),
        "salary": lambda: salary_factor(job, prefs),
        "commute": lambda: commute_factor(job, prefs),
        "recency": lambda: recency_factor(job, prefs, now),
        "remote": lambda: remote_factor(job, prefs),
    }
    factors = {
        name: factor for name, compute in computed.items() if (factor := compute()) is not None
    }
    total_weight = sum(weights[name] for name in factors)
    total = (
        100 * sum(weights[name] * f.score for name, f in factors.items()) / total_weight
        if total_weight
        else 0.0
    )
    return ScoreResult(
        total=round(total, 1),
        excluded_by=tuple(hard_filter_reasons(job, prefs)),
        factors=factors,
        weights=weights,
    )
