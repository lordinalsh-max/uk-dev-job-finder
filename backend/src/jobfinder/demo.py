"""A safe demo server: sample data, every credential blanked, the scheduler off.

    uv run python -m jobfinder.demo --db demo.db --reset [--port 8000]
    uv run python -m jobfinder.demo --db demo.db --site --scheduler --port 8081

Used for UI previews and the Playwright smoke test. Environment variables override `.env`,
so blanking them here means the demo can never fetch real sources, read the mailbox, call
the LLM or Companies House, or send notifications, whatever `.env` contains.
"""

import argparse
import os
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

# Every setting that holds a credential or turns on outside contact.
BLANKED = (
    "REED_API_KEY",
    "ADZUNA_APP_ID",
    "ADZUNA_APP_KEY",
    "COMPANIES_HOUSE_API_KEY",
    "ANTHROPIC_API_KEY",
    "IMAP_HOST",
    "IMAP_USER",
    "IMAP_PASSWORD",
    "NTFY_TOPIC",
)
DISABLED = ("ENABLE_SCHEDULER", "ENABLE_LLM", "ENABLE_SCRAPERS")

PROFILE = """Backend developer with six years of Python, mostly Django and FastAPI services \
on AWS (Lambda, ECS, RDS). Led the move of a monolith's billing module to event-driven \
services, cutting nightly batch time from 4 hours to 20 minutes. Comfortable with \
PostgreSQL tuning, pytest and CI/CD. Looking for a senior role with more system design."""

LOCATIONS: dict[str, tuple[float, float]] = {
    "Swindon": (51.5558, -1.7797),
    "Marlborough": (51.4205, -1.7275),
    "Chippenham": (51.4585, -2.1158),
    "London": (51.5073, -0.1277),
}

ADVERT = """We build forecasting tools for UK energy suppliers.

What you'll need:
- 5+ years of Python in production
- Experience with AWS (Lambda, S3, RDS)
- PostgreSQL and query tuning
- Automated testing with pytest

Nice to have:
- Terraform

Benefits:
- 25 days holiday plus bank holidays"""

# (title, company, place, remote policy, salary min, max, period, contract, source, days ago,
#  description)
JOBS: list[tuple[Any, ...]] = [
    (
        "Senior Python Developer",
        "Northfield Analytics",
        "Marlborough",
        "hybrid",
        65000,
        75000,
        "annual",
        "permanent",
        "reed",
        1,
        ADVERT,
    ),
    (
        "Python Engineer (Remote)",
        "Brightwater Energy",
        None,
        "remote",
        55000,
        65000,
        "annual",
        "permanent",
        "adzuna",
        2,
        "Fully remote Python engineer. FastAPI, GCP and Docker.\n\nRequirements:\n"
        "- Python and FastAPI\n- Google Cloud Platform\n- Docker",
    ),
    (
        "Backend Developer - Python/GCP",
        "Talent Bridge Recruitment",
        "London",
        "hybrid",
        70000,
        80000,
        "annual",
        "permanent",
        "reed",
        3,
        "Our client, a fintech, needs a Python developer. Hybrid, two days in London.\n\n"
        "Skills required:\n- Python\n- GCP\n- Kubernetes",
    ),
    (
        "Python Contractor",
        "Ferncliff Systems",
        None,
        "remote",
        500,
        550,
        "daily",
        "contract",
        "reed",
        2,
        "Six-month Python contract, outside IR35. Data pipelines on AWS.",
    ),
    (
        "Graduate Software Engineer",
        "Midshire Logistics",
        "Swindon",
        "onsite",
        28000,
        30000,
        "annual",
        "permanent",
        "adzuna",
        4,
        "Graduate role. Java and Python.",
    ),
    (
        "PHP Developer",
        "Oakleaf Digital",
        "Chippenham",
        "onsite",
        42000,
        45000,
        "annual",
        "permanent",
        "reed",
        5,
        "Laravel and PHP developer, Chippenham office.",
    ),
    (
        "Lead Data Engineer",
        "Cobalt Health",
        "London",
        "onsite",
        90000,
        100000,
        "annual",
        "permanent",
        "adzuna",
        6,
        "Python, Spark and AWS. Office-based.",
    ),
    # As a LinkedIn alert email delivers it: a snippet only, so the full advert needs pasting.
    (
        "Platform Engineer",
        "Harbourline",
        "Marlborough",
        "hybrid",
        60000,
        70000,
        "annual",
        "permanent",
        "linkedin",
        1,
        "Marlborough (Hybrid) - Actively recruiting",
    ),
]


def _blank_credentials() -> None:
    for name in BLANKED:
        os.environ[name] = ""
    for name in DISABLED:
        os.environ[name] = "false"


def seed(session: Any, now: datetime) -> None:
    """Sample preferences, jobs, applications and ingest history. Nothing external is called."""
    from jobfinder.applications.workflow import move_application, start_application
    from jobfinder.models import (
        ApplicationStatus,
        Company,
        IngestRun,
        IngestStatus,
        Job,
        JobListing,
    )
    from jobfinder.scoring.apply import rescore_jobs
    from jobfinder.scoring.preferences import Preferences, save_preferences

    prefs = Preferences.model_validate(
        {
            "locations": [
                {"name": name, "latitude": lat, "longitude": lon, "max_commute_miles": 20}
                for name, (lat, lon) in LOCATIONS.items()
                if name != "London"
            ]
            + [
                {
                    "name": "London",
                    "latitude": LOCATIONS["London"][0],
                    "longitude": LOCATIONS["London"][1],
                    "max_commute_miles": 10,
                    "remote_policies": ["hybrid", "unknown"],
                }
            ],
            "salary_floor": 50000,
            "salary_target": 75000,
            "must_have_tech": ["Python"],
            "nice_to_have_tech": ["AWS", "GCP"],
            "avoid_tech": ["PHP"],
            "profile": PROFILE,
        }
    )
    save_preferences(session, prefs, now)

    companies = {
        "Northfield Analytics": Company(
            name="Northfield Analytics",
            key="northfield analytics",
            lookup_status="matched",
            company_status="active",
            incorporated_on=date(2014, 3, 1),
            summary="Forecasting software for UK energy suppliers.",
        ),
        "Talent Bridge Recruitment": Company(
            name="Talent Bridge Recruitment",
            key="talent bridge recruitment",
            lookup_status="matched",
            is_recruiter=True,
        ),
    }
    for company in companies.values():
        session.add(company)
    session.commit()

    jobs: list[Job] = []
    for index, row in enumerate(JOBS, 1):
        title, company, place, remote, low, high, period, contract, source, age, text = row
        seen = now - timedelta(days=age)
        lat, lon = LOCATIONS[place] if place else (None, None)
        factor = {"annual": 1, "daily": 220}[period]
        job = Job(
            source=source,
            source_id=f"demo-{index}",
            url=(
                f"https://www.linkedin.com/jobs/view/{index}/"
                if source == "linkedin"
                else f"https://example.com/jobs/{index}"
            ),
            title=title,
            company_name=company,
            company_key=company.lower(),
            company_id=companies[company].id if company in companies else None,
            location_raw=place or "Remote",
            location_normalised=place,
            region="London" if place == "London" else ("South West" if place else None),
            latitude=lat,
            longitude=lon,
            remote_policy=remote,
            salary_min=low,
            salary_max=high,
            salary_period=period,
            salary_currency="GBP",
            salary_annual_min=low * factor,
            salary_annual_max=high * factor,
            contract_type=contract,
            description=text,
            posted_at=seen,
            first_seen_at=seen,
            last_seen_at=now,
        )
        session.add(job)
        session.commit()
        assert job.id is not None
        session.add(
            JobListing(
                job_id=job.id,
                source=source,
                source_id=f"demo-{index}",
                url=job.url,
                first_seen_at=seen,
                last_seen_at=now,
            )
        )
        jobs.append(job)
    session.commit()

    applied = start_application(session, jobs[0], now - timedelta(days=1))
    move_application(session, applied, ApplicationStatus.applied, now - timedelta(hours=20))
    applied.cv_version = "cv-python-2026"
    applied.next_action = "Chase the recruiter"
    applied.next_action_on = (now + timedelta(days=3)).date()
    session.add(applied)
    start_application(session, jobs[1], now - timedelta(hours=3))

    runs = [
        ("reed", IngestStatus.succeeded, 30, 4, None),
        ("reed", IngestStatus.succeeded, 6, 2, None),
        ("adzuna", IngestStatus.failed, 12, 0, "HTTPStatusError: 503 Service Unavailable"),
        ("adzuna", IngestStatus.failed, 6, 0, "HTTPStatusError: 503 Service Unavailable"),
    ]
    for source, status, hours_ago, new, error in runs:
        started = now - timedelta(hours=hours_ago)
        session.add(
            IngestRun(
                source=source,
                search="default",
                trigger="scheduler",
                status=status,
                started_at=started,
                finished_at=started + timedelta(seconds=40),
                fetched=new * 3,
                new=new,
                errors=int(status is IngestStatus.failed),
                error_message=error,
            )
        )
    session.commit()
    rescore_jobs(session, prefs, now)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jobfinder.demo", description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="SQLite file for the demo")
    parser.add_argument("--reset", action="store_true", help="delete and re-seed the database")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--site", action="store_true", help="serve the built frontend too, like `jobfinder serve`"
    )
    parser.add_argument(
        "--scheduler",
        action="store_true",
        help="run the scheduler (harmless here: with every credential blank, cycles fetch nothing)",
    )
    args = parser.parse_args(argv)

    db_path: Path = args.db.resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    _blank_credentials()
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    os.environ["BACKUP_DIR"] = str(db_path.parent / f"{db_path.stem}-backups")
    os.environ["LOG_FILE"] = str(db_path.parent / f"{db_path.stem}.log")
    if args.scheduler:
        os.environ["ENABLE_SCHEDULER"] = "true"

    # Imported only now, so settings are read with the overrides above.
    import uvicorn
    from sqlmodel import Session, SQLModel, select

    import jobfinder.models  # registers tables
    from jobfinder.core.config import get_settings
    from jobfinder.core.db import get_engine

    settings = get_settings()
    secrets = [
        settings.reed_api_key,
        settings.adzuna_app_key,
        settings.companies_house_api_key,
        settings.anthropic_api_key,
        settings.imap_password,
        settings.ntfy_topic,
    ]
    if (
        any(secret and secret.get_secret_value() for secret in secrets)
        or settings.imap_host
        or (settings.enable_scheduler and not args.scheduler)
        or settings.enable_llm
    ):
        raise SystemExit("refusing to start: a credential or the scheduler is still enabled")

    if args.reset:
        db_path.unlink(missing_ok=True)
    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        if session.exec(select(jobfinder.models.Job)).first() is None:
            seed(session, datetime.now(UTC))

    if args.site:
        from jobfinder.site import create_site

        uvicorn.run(create_site(settings.frontend_dist), host=args.host, port=args.port)
    else:
        uvicorn.run("jobfinder.main:app", host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
