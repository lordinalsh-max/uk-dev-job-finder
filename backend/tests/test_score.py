from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlmodel import Session, select

from jobfinder.models import ContractType, Job, RemotePolicy, SalaryPeriod, Seniority
from jobfinder.pipeline.normalised import normalise_job
from jobfinder.pipeline.store import store_jobs
from jobfinder.scoring.apply import rescore_jobs
from jobfinder.scoring.preferences import Preferences, PreferredLocation
from jobfinder.scoring.score import (
    JobFeatures,
    commute_factor,
    hard_filter_reasons,
    recency_factor,
    salary_factor,
    score_job,
    tech_factor,
)
from jobfinder.sources.base import RawJob
from tests.conftest import FakeGeocoder

NOW = datetime(2026, 9, 29, 12, 0, tzinfo=UTC)
LONDON = PreferredLocation(
    name="London", latitude=51.50732, longitude=-0.12765, max_commute_miles=25
)
# Real-world coordinates for fixtures.
READING = (51.4543, -0.9781)  # ~42 miles from London
MANCHESTER = (53.47962, -2.24455)  # ~163 miles

BASE = JobFeatures(
    title="Senior Python Developer",
    company_name="Acme Fintech Ltd",
    description="",
    tech_stack=frozenset({"Python", "AWS"}),
    seniority=Seniority.senior,
    remote_policy=RemotePolicy.hybrid,
    contract_type=ContractType.permanent,
    location="London",
    latitude=51.50732,
    longitude=-0.12765,
    salary_period=SalaryPeriod.annual,
    salary_min=70_000,
    salary_max=80_000,
    salary_annual_min=70_000,
    salary_annual_max=80_000,
    posted_at=NOW - timedelta(days=1),
)


def job(**changes: Any) -> JobFeatures:
    return replace(BASE, **changes)


def prefs(**fields: Any) -> Preferences:
    return Preferences.model_validate(fields)


# --- Hard filters -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("features", "preferences", "expected"),
    [
        pytest.param(job(), prefs(), [], id="no preferences: nothing filtered"),
        pytest.param(
            job(company_name="ACME FINTECH LIMITED"),
            prefs(excluded_companies=["Acme Fintech"]),
            ["excluded company: Acme Fintech"],
            id="excluded company matches despite suffix and case",
        ),
        pytest.param(
            job(title="Graduate Python Developer", seniority=Seniority.junior),
            prefs(excluded_title_keywords=["graduate"]),
            ["title contains 'graduate'"],
            id="excluded title keyword",
        ),
        pytest.param(
            job(description="Candidates must hold active SC clearance."),
            prefs(excluded_phrases=["SC clearance"]),
            ["mentions 'SC clearance'"],
            id="excluded phrase in description",
        ),
        pytest.param(
            job(title="Principal Engineer", seniority=Seniority.principal),
            prefs(seniority_min="mid", seniority_max="lead"),
            ["seniority 'principal' outside mid-lead"],
            id="seniority above range",
        ),
        pytest.param(
            job(seniority=Seniority.junior),
            prefs(seniority_min="mid"),
            ["seniority 'junior' outside mid-any"],
            id="seniority below range",
        ),
        pytest.param(
            job(seniority=None),
            prefs(seniority_min="mid", seniority_max="lead"),
            [],
            id="unknown seniority passes",
        ),
        pytest.param(
            job(remote_policy=RemotePolicy.onsite),
            prefs(accepted_remote_policies=["remote", "hybrid", "unknown"]),
            ["onsite roles not accepted"],
            id="remote policy not accepted",
        ),
        pytest.param(
            job(contract_type=ContractType.contract),
            prefs(accepted_contract_types=["permanent", "unknown"]),
            ["contract contracts not accepted"],
            id="contract type not accepted",
        ),
        pytest.param(
            job(salary_annual_min=40_000, salary_annual_max=45_000),
            prefs(salary_floor=50_000),
            ["salary £45k below floor £50k"],
            id="below salary floor",
        ),
        pytest.param(
            job(salary_annual_min=45_000, salary_annual_max=55_000),
            prefs(salary_floor=50_000),
            [],
            id="range reaching the floor passes",
        ),
        pytest.param(
            job(salary_min=None, salary_max=None, salary_annual_min=None, salary_annual_max=None),
            prefs(salary_floor=50_000),
            [],
            id="no salary given passes",
        ),
        pytest.param(
            job(
                salary_period=SalaryPeriod.daily,
                salary_min=350,
                salary_max=375,
                salary_annual_min=77_000,
                salary_annual_max=82_500,
            ),
            prefs(salary_floor=50_000, day_rate_floor=400),
            ["day rate £375 below floor £400"],
            id="day rate checked against day-rate floor",
        ),
        pytest.param(
            job(
                salary_period=SalaryPeriod.daily,
                salary_min=500,
                salary_max=550,
                salary_annual_min=110_000,
                salary_annual_max=121_000,
            ),
            prefs(salary_floor=150_000),
            ["salary £121k below floor £150k"],
            id="day rate without day-rate floor uses annualised",
        ),
        pytest.param(
            job(latitude=READING[0], longitude=READING[1], location="Reading"),
            prefs(locations=[LONDON]),
            ["37 miles from London, beyond commute range"],
            id="hybrid beyond commute range",
        ),
        pytest.param(
            job(
                latitude=MANCHESTER[0],
                longitude=MANCHESTER[1],
                remote_policy=RemotePolicy.remote,
            ),
            prefs(locations=[LONDON]),
            [],
            id="remote job far away passes",
        ),
        pytest.param(
            job(latitude=None, longitude=None, location=None),
            prefs(locations=[LONDON]),
            [],
            id="unknown location passes",
        ),
        pytest.param(
            job(latitude=READING[0], longitude=READING[1]),
            prefs(
                locations=[LONDON, {"name": "Reading", "latitude": 51.4543, "longitude": -0.9781}]
            ),
            [],
            id="within range of a second location",
        ),
    ],
)
def test_hard_filters(features: JobFeatures, preferences: Preferences, expected: list[str]) -> None:
    assert hard_filter_reasons(features, preferences) == expected


# --- Factors ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tech", "preferences", "score"),
    [
        ({"Python", "AWS"}, prefs(must_have_tech=["Python"]), 1.0),
        ({"Java"}, prefs(must_have_tech=["Python"]), 0.0),
        ({"Python"}, prefs(must_have_tech=["Python", "Go"]), 0.5),
        # must 1/1 weighted 0.7, nice 1/2 weighted 0.3 -> 0.85
        (
            {"Python", "AWS"},
            prefs(must_have_tech=["Python"], nice_to_have_tech=["AWS", "GCP"]),
            0.85,
        ),
        ({"Python", "PHP"}, prefs(must_have_tech=["Python"], avoid_tech=["PHP"]), 0.75),
        ({"PHP"}, prefs(avoid_tech=["PHP"]), 0.75),
    ],
)
def test_tech_factor(tech: set[str], preferences: Preferences, score: float) -> None:
    factor = tech_factor(job(tech_stack=frozenset(tech)), preferences)
    assert factor is not None
    assert factor.score == pytest.approx(score)


def test_tech_factor_details_list_matches() -> None:
    factor = tech_factor(
        job(tech_stack=frozenset({"Python", "PHP"})),
        prefs(must_have_tech=["python"], nice_to_have_tech=["AWS"], avoid_tech=["PHP"]),
    )
    assert factor is not None
    assert factor.detail == "must-have 1/1 (Python); nice 0/1; avoid: PHP"


@pytest.mark.parametrize(
    ("annual", "score", "detail"),
    [
        ((50_000, 50_000), 0.0, "£50k vs floor £50k, target £80k"),
        ((60_000, 70_000), 0.5, "£65k vs floor £50k, target £80k"),
        ((90_000, 100_000), 1.0, "£95k vs floor £50k, target £80k"),
        ((None, None), 0.5, "no salary stated"),
    ],
)
def test_salary_factor(
    annual: tuple[float | None, float | None], score: float, detail: str
) -> None:
    factor = salary_factor(
        job(salary_annual_min=annual[0], salary_annual_max=annual[1]),
        prefs(salary_floor=50_000, salary_target=80_000),
    )
    assert factor is not None
    assert factor.score == pytest.approx(score)
    assert factor.detail == detail


def test_salary_factor_labels_annualised_day_rates() -> None:
    factor = salary_factor(
        job(salary_period=SalaryPeriod.daily, salary_annual_min=110_000, salary_annual_max=110_000),
        prefs(salary_floor=50_000),
    )
    assert factor is not None
    assert factor.detail.endswith("(daily rate annualised)")


def test_commute_factor() -> None:
    p = prefs(locations=[LONDON])
    here = commute_factor(job(remote_policy=RemotePolicy.onsite), p)
    hybrid_far = commute_factor(
        job(remote_policy=RemotePolicy.hybrid, latitude=51.75, longitude=-0.34), p
    )  # St Albans, ~20 miles
    onsite_far = commute_factor(
        job(remote_policy=RemotePolicy.onsite, latitude=51.75, longitude=-0.34), p
    )
    remote = commute_factor(job(remote_policy=RemotePolicy.remote, latitude=None), p)
    unknown = commute_factor(job(latitude=None, longitude=None), p)

    assert here is not None
    assert hybrid_far is not None
    assert onsite_far is not None
    assert remote is not None
    assert unknown is not None
    assert here.score == pytest.approx(1.0)
    assert hybrid_far.score > onsite_far.score > 0  # hybrid commutes less often
    assert remote.score == 1.0
    assert unknown.score == 0.5
    assert commute_factor(job(), prefs()) is None  # no locations configured


@pytest.mark.parametrize(("age_days", "score"), [(0, 1.0), (7, 0.5), (14, 0.25), (-1, 1.0)])
def test_recency_factor(age_days: float, score: float) -> None:
    factor = recency_factor(job(posted_at=NOW - timedelta(days=age_days)), prefs(), NOW)
    assert factor.score == pytest.approx(score)


def test_unconfigured_factors_drop_out_of_the_average() -> None:
    result = score_job(job(), prefs(), NOW)
    assert set(result.factors) == {"recency", "remote"}


def test_breakdown_points_add_up_to_total() -> None:
    p = prefs(
        locations=[LONDON],
        salary_floor=50_000,
        must_have_tech=["Python"],
        nice_to_have_tech=["Go"],
    )
    result = score_job(job(), p, NOW)
    breakdown = result.breakdown()

    assert set(breakdown["factors"]) == {"tech", "salary", "commute", "recency", "remote"}
    points = sum(f["points"] for f in breakdown["factors"].values())
    assert points == pytest.approx(result.total, abs=0.3)
    assert breakdown["passed"] is True
    assert 0 <= result.total <= 100


def test_weights_change_the_ranking() -> None:
    cheap_remote = job(
        remote_policy=RemotePolicy.remote, salary_annual_min=50_000, salary_annual_max=55_000
    )
    rich_onsite = job(
        remote_policy=RemotePolicy.onsite, salary_annual_min=95_000, salary_annual_max=100_000
    )
    base = {"salary_floor": 50_000, "salary_target": 100_000}
    salary_heavy = prefs(**base, weights={"salary": 90, "remote": 10, "recency": 0})
    remote_heavy = prefs(**base, weights={"salary": 10, "remote": 90, "recency": 0})

    assert (
        score_job(rich_onsite, salary_heavy, NOW).total
        > score_job(cheap_remote, salary_heavy, NOW).total
    )
    assert (
        score_job(cheap_remote, remote_heavy, NOW).total
        > score_job(rich_onsite, remote_heavy, NOW).total
    )


# --- The plan's named edge cases, from raw listing to stored score --------------------------

EDGE_PREFS = prefs(
    locations=[
        {"name": "London", "latitude": 51.50732, "longitude": -0.12765, "max_commute_miles": 25}
    ],
    salary_floor=50_000,
    salary_target=90_000,
    must_have_tech=["Python"],
)


def _raw(source_id: str, **fields: Any) -> RawJob:
    base: dict[str, Any] = {
        "source": "test",
        "source_id": source_id,
        "url": f"https://example.com/{source_id}",
        "title": "Python Developer",
        "company_name": f"Company {source_id}",
        "description": "Python and AWS.",
        "posted_at": NOW - timedelta(days=1),
    }
    return RawJob.model_validate(base | fields)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("raw", "passed", "checks"),
    [
        pytest.param(
            _raw("1", location_raw="London"),
            True,
            {"salary": "no salary stated"},
            id="no salary given",
        ),
        pytest.param(
            _raw("2", location_raw="London", salary_min=450, salary_max=500, salary_period="daily"),
            True,
            {"salary": "£104k vs floor £50k, target £90k (daily rate annualised)"},
            id="day rate annualised above floor",
        ),
        pytest.param(
            _raw("3", location_raw="London", description="Python and AWS. £200 - £220 per day."),
            False,
            {"salary": "£46k vs floor £50k, target £90k (daily rate annualised)"},
            id="day rate parsed from text, below floor",
        ),
        pytest.param(
            _raw("4", location_raw="London (hybrid)"),
            True,
            {"commute": "0 miles from London (hybrid)", "remote": "hybrid"},
            id="London (hybrid)",
        ),
        pytest.param(
            _raw("5", location_raw="Remote UK only"),
            True,
            {"commute": "remote", "remote": "remote"},
            id="Remote UK only",
        ),
        pytest.param(
            _raw("6", location_raw="Manchester (hybrid)"),
            False,
            {"commute": "163 miles from London (hybrid)"},
            id="hybrid outside commute range",
        ),
    ],
)
async def test_edge_cases_end_to_end(
    session: Session, raw: RawJob, passed: bool, checks: dict[str, str]
) -> None:
    store_jobs(session, [await normalise_job(raw, FakeGeocoder())], NOW)
    rescore_jobs(session, EDGE_PREFS, NOW)

    stored = session.exec(select(Job)).one()
    breakdown = stored.score_breakdown
    assert breakdown is not None
    assert stored.filtered_out is (not passed)
    assert breakdown["passed"] is passed
    for factor, detail in checks.items():
        assert breakdown["factors"][factor]["detail"] == detail
    assert stored.tech_stack == ["Python", "AWS"]


# --- Per-location work patterns (e.g. London only if hybrid) --------------------------------

SWINDON = {"name": "Swindon", "latitude": 51.5558, "longitude": -1.7797, "max_commute_miles": 12}
LONDON_HYBRID = {
    "name": "London",
    "latitude": 51.50732,
    "longitude": -0.12765,
    "max_commute_miles": 15,
    "remote_policies": ["hybrid", "unknown"],
}
MARLBOROUGH = (51.4205, -1.7275)  # ~10 miles from Swindon


@pytest.mark.parametrize(
    ("features", "expected"),
    [
        pytest.param(job(remote_policy=RemotePolicy.hybrid), [], id="London hybrid"),
        pytest.param(job(remote_policy=RemotePolicy.unknown), [], id="London, pattern unknown"),
        pytest.param(
            job(remote_policy=RemotePolicy.onsite),
            ["71 miles from Swindon, beyond commute range"],
            id="London onsite",
        ),
        pytest.param(
            job(
                remote_policy=RemotePolicy.onsite, latitude=MARLBOROUGH[0], longitude=MARLBOROUGH[1]
            ),
            [],
            id="Marlborough onsite",
        ),
        pytest.param(
            job(remote_policy=RemotePolicy.remote, latitude=None, longitude=None), [], id="remote"
        ),
    ],
)
def test_location_specific_work_patterns(features: JobFeatures, expected: list[str]) -> None:
    assert hard_filter_reasons(features, prefs(locations=[SWINDON, LONDON_HYBRID])) == expected


def test_no_location_accepts_the_pattern() -> None:
    london_only = prefs(locations=[LONDON_HYBRID])
    onsite = job(remote_policy=RemotePolicy.onsite)

    assert hard_filter_reasons(onsite, london_only) == ["no preferred location takes onsite roles"]
    factor = commute_factor(onsite, london_only)
    assert factor is not None
    assert factor.score == 0.0


def test_london_hybrid_scores_like_a_local_commute() -> None:
    p = prefs(locations=[SWINDON, LONDON_HYBRID])
    factor = commute_factor(job(remote_policy=RemotePolicy.hybrid), p)
    assert factor is not None
    assert factor.score == pytest.approx(1.0)
    assert factor.detail == "0 miles from London (hybrid)"


@pytest.mark.parametrize(
    ("hours", "label"),
    [(3, "posted today"), (30, "posted yesterday"), (4.7 * 24, "posted 4 days ago")],
)
def test_recency_label_counts_whole_days(hours: float, label: str) -> None:
    factor = recency_factor(job(posted_at=NOW - timedelta(hours=hours)), prefs(), NOW)
    assert factor.detail == label
