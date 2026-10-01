from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlmodel import Session, select

from jobfinder.applications.aids import (
    Requirement,
    pointers,
    requirements,
    requirements_from_advert,
)
from jobfinder.applications.workflow import (
    application_for,
    move_application,
    set_job_status,
    start_application,
)
from jobfinder.enrichment.schemas import JobExtraction
from jobfinder.models import (
    ApplicationEvent,
    ApplicationStatus,
    Company,
    IR35Status,
    Job,
    JobStatus,
)

T0 = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)
A = ApplicationStatus


def _job(session: Session, **fields: Any) -> Job:
    base: dict[str, Any] = {
        "source": "reed",
        "source_id": "1",
        "url": "u",
        "title": "Python Developer",
        "company_name": "Acme",
        "first_seen_at": T0,
        "last_seen_at": T0,
    }
    job = Job(**(base | fields))
    session.add(job)
    session.commit()
    return job


def _stage(session: Session, job: Job) -> ApplicationStatus | None:
    app = application_for(session, job)
    return app.status if app else None


# --- Workflow -----------------------------------------------------------------------------


def test_shortlisting_creates_and_unshortlisting_removes(session: Session) -> None:
    job = _job(session)

    set_job_status(session, job, JobStatus.shortlisted, T0)
    assert (job.status, _stage(session, job)) == (JobStatus.shortlisted, A.shortlisted)

    set_job_status(session, job, JobStatus.new, T0)
    assert (job.status, _stage(session, job)) == (JobStatus.new, None)
    assert session.exec(select(ApplicationEvent)).all() == []  # history removed with it


def test_marking_applied_records_date_and_history(session: Session) -> None:
    job = _job(session)
    set_job_status(session, job, JobStatus.shortlisted, T0)
    set_job_status(session, job, JobStatus.applied, T0 + timedelta(days=1))

    app = application_for(session, job)
    assert app is not None
    assert (app.status, app.applied_at) == (A.applied, T0 + timedelta(days=1))
    events = session.exec(select(ApplicationEvent).order_by(ApplicationEvent.id)).all()  # type: ignore[arg-type]
    assert [(e.from_status, e.to_status) for e in events] == [
        (None, A.shortlisted),
        (A.shortlisted, A.applied),
    ]


def test_applied_jobs_keep_their_application(session: Session) -> None:
    job = _job(session)
    set_job_status(session, job, JobStatus.applied, T0)

    set_job_status(session, job, JobStatus.dismissed, T0)  # e.g. a stray dashboard click
    set_job_status(session, job, JobStatus.shortlisted, T0)

    assert (job.status, _stage(session, job)) == (JobStatus.applied, A.applied)


@pytest.mark.parametrize(
    ("path", "job_status"),
    [
        ([A.applied, A.interviewing, A.offer], JobStatus.applied),
        ([A.applied, A.rejected], JobStatus.applied),
        ([A.withdrawn], JobStatus.dismissed),  # withdrew before applying
        ([A.applied, A.withdrawn], JobStatus.applied),
        ([A.applied, A.shortlisted], JobStatus.shortlisted),  # dragged back on the board
    ],
)
def test_tracker_moves_keep_job_status_in_step(
    session: Session, path: list[ApplicationStatus], job_status: JobStatus
) -> None:
    job = _job(session)
    app = start_application(session, job, T0)
    for step, status in enumerate(path, 1):
        move_application(session, app, status, T0 + timedelta(days=step))

    assert app.status is path[-1]
    assert job.status is job_status
    if A.applied in path:
        assert app.applied_at == T0 + timedelta(days=path.index(A.applied) + 1)  # first time only


def test_start_application_is_idempotent(session: Session) -> None:
    job = _job(session)
    first = start_application(session, job, T0)
    move_application(session, first, A.interviewing, T0)
    assert start_application(session, job, T0).id == first.id
    assert first.status is A.interviewing


def test_new_is_not_a_tracker_stage(session: Session) -> None:
    app = start_application(session, _job(session), T0)
    with pytest.raises(ValueError, match="not a tracker stage"):
        move_application(session, app, A.new, T0)


# --- Requirements ---------------------------------------------------------------------------

ADVERT = """Senior Python Developer

About the role
• Build payment APIs

What you'll need:
• 5+ years of Python
• Experience with PostgreSQL and AWS
- Strong testing habits;

Nice to have
• Kubernetes

Benefits
• 25 days holiday"""


def test_requirements_from_advert_section_only() -> None:
    assert requirements_from_advert(ADVERT) == [
        "5+ years of Python",
        "Experience with PostgreSQL and AWS",
        "Strong testing habits",
    ]


@pytest.mark.parametrize(
    "advert",
    ["No bullets here at all.", "Benefits\n• Free lunch", ""],
)
def test_no_requirements_section(advert: str) -> None:
    assert requirements_from_advert(advert) == []


def test_requirements_prefer_llm_and_carry_ticks(session: Session) -> None:
    extraction = JobExtraction(
        tech_stack=[],
        seniority="senior",
        ir35="unknown",
        visa_sponsorship="unknown",
        years_experience_min=5,
        remote_policy="hybrid",
        office_days_per_week=2,
        key_requirements=["5+ years Python", "Kubernetes in production"],
        summary="s",
    )
    job = _job(
        session,
        description=ADVERT,
        llm_extraction=extraction.model_dump(mode="json"),
        requirement_checks={"5+ years Python": True},
    )

    reqs, source = requirements(job)

    assert source == "llm"
    assert reqs == [
        Requirement("5+ years Python", True),
        Requirement("Kubernetes in production", False),
    ]
    plain = _job(session, source_id="2", description=ADVERT)
    assert requirements(plain)[1] == "advert"


# --- Pointers -------------------------------------------------------------------------------


def test_pointers(session: Session) -> None:
    job = _job(session, tech_stack=["Python", "AWS", "Java"], ir35=IR35Status.inside)
    reqs = [Requirement("5+ years Python", True), Requirement("Kubernetes", False)]
    company = Company(
        name="Acme",
        key="acme",
        summary="Builds payment software. Founded 2010.",
        incorporated_on=date(2010, 1, 1),
    )

    result = pointers(job, reqs, ["Python", "AWS", "Go"], company)

    kinds = [p.kind for p in result]
    assert kinds == ["strength", "strength", "gap", "company", "practical"]
    assert "Python, AWS" in result[0].text
    assert "5+ years Python" in result[1].text
    assert "Kubernetes" in result[2].text
    assert "Builds payment software." in result[3].text


def test_agency_pointer_comes_first(session: Session) -> None:
    job = _job(session)
    agency = Company(name="Noir", key="noir", is_recruiter=True)
    result = pointers(job, [], [], agency)
    assert result[0].kind == "practical"
    assert "agency" in result[0].text


# Formats seen in real Reed adverts (rewritten, not copied).
DOT = chr(0x00B7)
BULLET = chr(0x2022)
ELLIPSIS = chr(0x2026)


@pytest.mark.parametrize(
    ("advert", "expected"),
    [
        pytest.param(
            f"Job requirements:\n{BULLET} Python\n{BULLET} SQL",
            ["Python", "SQL"],
            id="heading not at line start",
        ),
        pytest.param(
            f"What experience does the engineer need?\n{BULLET} 3 years of Go",
            ["3 years of Go"],
            id="question heading",
        ),
        pytest.param(
            f"We need the developer to have{ELLIPSIS}.\n{BULLET} React",
            ["React"],
            id="ellipsis heading",
        ),
        pytest.param(f"What you'll bring\n{BULLET} C# and .NET", ["C# and .NET"], id="bring"),
        pytest.param(
            f"Requirements\n{DOT} Azure\n{DOT} Terraform",
            ["Azure", "Terraform"],
            id="middle-dot bullets",
        ),
        pytest.param(
            f"About you\n{BULLET}\nA degree in Computer Science",
            ["A degree in Computer Science"],
            id="bullet glyph on its own line",
        ),
        pytest.param(f"Desirable skills\n{BULLET} Kubernetes", [], id="desirable is not required"),
        pytest.param(
            f"Our programme includes:\n{BULLET} Java course", [], id="training course list"
        ),
        pytest.param(f"Salary expectations:\n{BULLET} 30k", [], id="salary list"),
        pytest.param(
            f"Requirements\n{BULLET} Python\nBenefits\n{BULLET} Pension\n"
            f"Skills required:\n{BULLET} AWS",
            ["Python", "AWS"],
            id="sections switch on and off",
        ),
        pytest.param(
            f"Requirements\n{BULLET} Python\nExperience using Docker.\n{BULLET} Git",
            ["Python", "Git"],
            id="sentence inside a section keeps it open",
        ),
    ],
)
def test_requirements_real_world_formats(advert: str, expected: list[str]) -> None:
    assert requirements_from_advert(advert) == expected
