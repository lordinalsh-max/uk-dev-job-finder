"""Command-line entry point.

jobfinder ingest --source reed|adzuna|all   fetch, store, then rescore everything
jobfinder preferences show|load FILE        view or replace scoring preferences (JSON)
jobfinder rescore                           re-run keyword extraction and scoring
jobfinder top [--limit N] [--all]           best matches, with why
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

import httpx
from pydantic import ValidationError
from sqlalchemy import Engine, inspect
from sqlmodel import Session, col, select

from jobfinder import __version__
from jobfinder.core.config import get_settings
from jobfinder.core.db import get_engine
from jobfinder.core.logging import configure_logging
from jobfinder.enrichment.keywords import unknown_tech
from jobfinder.models import IngestStatus, Job, UserPreferences
from jobfinder.pipeline.ingest import default_since, run_ingest, utcnow
from jobfinder.pipeline.location import CachedGeocoder, PostcodesIoGeocoder
from jobfinder.scoring.apply import rescore_jobs
from jobfinder.scoring.preferences import (
    Preferences,
    geocode_locations,
    load_preferences,
    save_preferences,
)
from jobfinder.sources.base import SearchQuery
from jobfinder.sources.registry import SOURCE_NAMES, SourceNotConfiguredError, build_source

USER_AGENT = f"jobfinder/{__version__} (personal job search)"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobfinder")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser("ingest", help="fetch jobs from sources, store and score them")
    ingest.add_argument(
        "--source",
        required=True,
        choices=[*SOURCE_NAMES, "all"],
        help="'all' runs every source that has credentials",
    )
    ingest.add_argument("--keywords", default="software developer")
    ingest.add_argument("--location", help="e.g. London")
    ingest.add_argument("--distance", type=int, help="miles from --location")
    ingest.add_argument("--min-salary", type=int)
    ingest.add_argument(
        "--since-days",
        type=int,
        help="only jobs posted in the last N days (default: since the source's last good run)",
    )

    prefs = commands.add_parser("preferences", help="view or replace scoring preferences")
    prefs_commands = prefs.add_subparsers(dest="action", required=True)
    prefs_commands.add_parser("show", help="print current preferences as JSON")
    load = prefs_commands.add_parser("load", help="replace preferences from a JSON file")
    load.add_argument("file", type=Path)

    commands.add_parser("rescore", help="re-run keyword extraction and scoring on all jobs")

    top = commands.add_parser("top", help="show the best-scoring jobs")
    top.add_argument("--limit", type=int, default=15)
    top.add_argument("--all", action="store_true", help="include jobs excluded by hard filters")
    return parser


def _database_ready(engine: Engine) -> bool:
    if inspect(engine).has_table(UserPreferences.__table__.name):  # type: ignore[attr-defined]
        return True
    print("Database is not initialised. Run: uv run alembic upgrade head", file=sys.stderr)
    return False


def _near(prefs: Preferences) -> list[tuple[float, float]]:
    return [
        (loc.latitude, loc.longitude)
        for loc in prefs.locations
        if loc.latitude is not None and loc.longitude is not None
    ]


def _rescore(session: Session) -> None:
    result = rescore_jobs(session, load_preferences(session), utcnow())
    print(f"scored {result.scored} jobs, {result.passed} pass your filters")


async def _ingest(args: argparse.Namespace, engine: Engine) -> int:
    settings = get_settings()
    query = SearchQuery(
        keywords=args.keywords,
        location=args.location,
        distance_miles=args.distance,
        min_salary=args.min_salary,
    )
    names = list(SOURCE_NAMES) if args.source == "all" else [args.source]
    succeeded: list[bool] = []

    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT}) as client:
        with Session(engine) as session:
            near = _near(load_preferences(session))
            geocoder = CachedGeocoder(session, PostcodesIoGeocoder(client, near=near))
            for name in names:
                try:
                    source = build_source(name, settings, client)
                except SourceNotConfiguredError as exc:
                    print(f"{name}: skipped, {exc}. Add it to .env.", file=sys.stderr)
                    continue
                now = utcnow()
                since = (
                    now - timedelta(days=args.since_days)
                    if args.since_days is not None
                    else default_since(session, name, now)
                )
                run = await run_ingest(
                    session, source, query, since, geocoder=geocoder, trigger="cli"
                )
                succeeded.append(run.status is IngestStatus.succeeded)
                print(
                    f"{run.source}: {run.status} (run #{run.id}) - fetched {run.fetched}, "
                    f"new {run.new}, merged {run.merged}, updated {run.updated}"
                )
                if run.status is not IngestStatus.succeeded:
                    print(f"  error: {run.error_message}", file=sys.stderr)
            if succeeded:
                _rescore(session)

    if not succeeded:
        return 2
    return 0 if all(succeeded) else 1


def _read_preferences(path: Path) -> Preferences | None:
    try:
        # utf-8-sig: Windows editors and PowerShell often add a byte-order mark.
        return Preferences.model_validate_json(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValidationError) as exc:
        print(f"could not load {path}: {exc}", file=sys.stderr)
        return None


async def _load_preferences(prefs: Preferences, path: Path, engine: Engine) -> int:
    for field in ("must_have_tech", "nice_to_have_tech", "avoid_tech"):
        unknown = unknown_tech(getattr(prefs, field))
        if unknown:
            print(
                f"warning: {field} has tech the keyword dictionary doesn't know, so it will "
                f"never match: {', '.join(unknown)} (add it in enrichment/keywords.py)",
                file=sys.stderr,
            )

    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT}) as client:
        with Session(engine) as session:
            try:
                prefs = await geocode_locations(
                    prefs, CachedGeocoder(session, PostcodesIoGeocoder(client))
                )
            except ValueError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            save_preferences(session, prefs, utcnow())
            print(f"saved preferences from {path}")
            _rescore(session)
    return 0


def _show_top(session: Session, limit: int, include_filtered: bool) -> None:
    statement = select(Job).where(col(Job.score).is_not(None))
    if not include_filtered:
        statement = statement.where(col(Job.filtered_out).is_(False))
    jobs = session.exec(statement.order_by(col(Job.score).desc()).limit(limit)).all()
    if not jobs:
        print("no scored jobs yet: run `jobfinder ingest` first")
        return
    for job in jobs:
        breakdown = job.score_breakdown or {}
        where = job.location_normalised or job.location_raw or "?"
        salary = (
            f"£{job.salary_annual_min or job.salary_annual_max:,.0f}"
            if job.salary_annual_min or job.salary_annual_max
            else "no salary"
        )
        print(f"{job.score:5.1f}  {job.title} - {job.company_name}")
        print(f"       {where} ({job.remote_policy}) | {salary} | {', '.join(job.tech_stack[:6])}")
        factors = breakdown.get("factors", {})
        print(
            "       "
            + " | ".join(
                f"{name} {info['points']:g}: {info['detail']}" for name, info in factors.items()
            )
        )
        if breakdown.get("excluded_by"):
            print(f"       EXCLUDED: {'; '.join(breakdown['excluded_by'])}")
        print(f"       {job.url}")


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    configure_logging(get_settings().log_level)
    engine = get_engine()
    if not _database_ready(engine):
        return 2

    if args.command == "ingest":
        return asyncio.run(_ingest(args, engine))
    if args.command == "preferences" and args.action == "load":
        prefs = _read_preferences(args.file)
        return 2 if prefs is None else asyncio.run(_load_preferences(prefs, args.file, engine))
    with Session(engine) as session:
        if args.command == "preferences":
            print(json.dumps(load_preferences(session).model_dump(mode="json"), indent=2))
        elif args.command == "rescore":
            _rescore(session)
        elif args.command == "top":
            _show_top(session, args.limit, args.all)
    return 0
