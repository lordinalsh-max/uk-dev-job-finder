"""Command-line entry point: `jobfinder ingest --source reed|adzuna|all`."""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import timedelta

import httpx
from sqlalchemy import inspect
from sqlmodel import Session

from jobfinder import __version__
from jobfinder.core.config import get_settings
from jobfinder.core.db import get_engine
from jobfinder.core.logging import configure_logging
from jobfinder.models import IngestRun, IngestStatus
from jobfinder.pipeline.ingest import default_since, run_ingest, utcnow
from jobfinder.pipeline.location import CachedGeocoder, PostcodesIoGeocoder
from jobfinder.sources.base import SearchQuery
from jobfinder.sources.registry import SOURCE_NAMES, SourceNotConfiguredError, build_source

USER_AGENT = f"jobfinder/{__version__} (personal job search)"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobfinder")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser("ingest", help="fetch jobs from sources and store them")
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
    return parser


async def _ingest(args: argparse.Namespace) -> int:
    settings = get_settings()
    engine = get_engine()
    if not inspect(engine).has_table(IngestRun.__table__.name):  # type: ignore[attr-defined]
        print("Database is not initialised. Run: uv run alembic upgrade head", file=sys.stderr)
        return 2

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
            geocoder = CachedGeocoder(session, PostcodesIoGeocoder(client))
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

    if not succeeded:
        return 2
    return 0 if all(succeeded) else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    configure_logging(get_settings().log_level)
    if args.command == "ingest":
        return asyncio.run(_ingest(args))
    raise AssertionError(f"unhandled command {args.command}")
