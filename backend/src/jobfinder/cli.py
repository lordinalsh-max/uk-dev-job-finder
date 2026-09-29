"""Command-line entry point: `jobfinder ingest --source reed`."""

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence
from datetime import timedelta

import httpx
from sqlalchemy import inspect
from sqlmodel import Session

from jobfinder import __version__
from jobfinder.core.config import get_settings
from jobfinder.core.db import get_engine
from jobfinder.models import IngestRun, IngestStatus
from jobfinder.pipeline.ingest import run_ingest, utcnow
from jobfinder.sources.base import SearchQuery
from jobfinder.sources.registry import SOURCE_NAMES, SourceNotConfiguredError, build_source

USER_AGENT = f"jobfinder/{__version__} (personal job search)"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobfinder")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser("ingest", help="fetch jobs from a source and store them")
    ingest.add_argument("--source", required=True, choices=SOURCE_NAMES)
    ingest.add_argument("--keywords", default="software developer")
    ingest.add_argument("--location", help="e.g. London")
    ingest.add_argument("--distance", type=int, help="miles from --location")
    ingest.add_argument("--min-salary", type=int)
    ingest.add_argument(
        "--since-days", type=int, default=7, help="only jobs posted in the last N days"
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
    since = utcnow() - timedelta(days=args.since_days)

    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": USER_AGENT}) as client:
        try:
            source = build_source(args.source, settings, client)
        except SourceNotConfiguredError as exc:
            print(f"{args.source}: {exc}. Add it to .env.", file=sys.stderr)
            return 2
        with Session(engine) as session:
            run = await run_ingest(session, source, query, since, trigger="cli")

    print(
        f"{run.source}: {run.status} (run #{run.id}) - "
        f"fetched {run.fetched}, new {run.new}, updated {run.updated}"
    )
    if run.status is not IngestStatus.succeeded:
        print(f"error: {run.error_message}", file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    logging.basicConfig(
        level=get_settings().log_level, format="%(levelname)s %(name)s: %(message)s"
    )
    if args.command == "ingest":
        return asyncio.run(_ingest(args))
    raise AssertionError(f"unhandled command {args.command}")
