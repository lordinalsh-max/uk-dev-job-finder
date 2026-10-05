"""Command-line entry point.

jobfinder ingest [--source S] [--keywords K]  run saved searches (or a one-off search), rescore
jobfinder scheduled-run                        one scheduler cycle: backoff + notifications
jobfinder notify [--test]                      send pending match notifications (ntfy)
jobfinder preferences show|load FILE           view or replace preferences (JSON)
jobfinder rescore                              re-run keyword extraction and scoring
jobfinder top [--limit N] [--all]              best matches, with why
jobfinder backup [--list]                      back up the SQLite database now
jobfinder serve [--port 8080]                  always-on: API + built UI + scheduler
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

from jobfinder.core.backup import backup_database, list_backups
from jobfinder.core.config import DEFAULT_LOG_FILE, Settings, get_settings
from jobfinder.core.db import get_engine
from jobfinder.core.logging import configure_logging
from jobfinder.enrichment.keywords import unknown_tech
from jobfinder.enrichment.run import EnrichSummary, enrich_all
from jobfinder.models import IngestStatus, Job, UserPreferences
from jobfinder.notifications import Notification, build_notifier, notify_new_matches
from jobfinder.pipeline.ingest import utcnow
from jobfinder.pipeline.location import CachedGeocoder, PostcodesIoGeocoder
from jobfinder.pipeline.runner import (
    IngestSummary,
    exclusive_ingest,
    http_client,
    ingest_sources,
)
from jobfinder.scheduler import scheduled_ingest
from jobfinder.scoring.apply import RescoreResult, rescore_jobs, update_preferences
from jobfinder.scoring.preferences import Preferences, SavedSearch, load_preferences
from jobfinder.sources.base import SourceError
from jobfinder.sources.email_alerts import parse_email
from jobfinder.sources.registry import SOURCE_NAMES, SourceNotConfiguredError, build_mailbox


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobfinder")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser("ingest", help="fetch jobs from sources, store and score them")
    ingest.add_argument(
        "--source",
        default="all",
        choices=[*SOURCE_NAMES, "all"],
        help="default 'all': every source that has credentials",
    )
    ingest.add_argument(
        "--keywords", help="one-off search instead of your saved searches (preferences.searches)"
    )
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
    commands.add_parser(
        "enrich",
        help="Companies House lookups and LLM extraction for stored jobs (whatever is configured)",
    )

    top = commands.add_parser("top", help="show the best-scoring jobs")
    top.add_argument("--limit", type=int, default=15)
    top.add_argument("--all", action="store_true", help="include jobs excluded by hard filters")

    notify = commands.add_parser("notify", help="send pending match notifications now (ntfy)")
    notify.add_argument("--test", action="store_true", help="send a test message only")

    check = commands.add_parser(
        "email-check",
        help="read recent alert emails and show what the parsers find (nothing is stored)",
    )
    check.add_argument("--days", type=int, default=7)
    check.add_argument(
        "--save",
        type=Path,
        help="also save the raw .eml files to this folder (they contain personal data)",
    )

    serve = commands.add_parser(
        "serve",
        help="always-on mode: migrate, then serve the API (/api) and the built frontend, "
        "with the scheduler",
    )
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)

    backup = commands.add_parser(
        "backup", help="copy the database to BACKUP_DIR (keeps the newest BACKUP_KEEP)"
    )
    backup.add_argument("--list", action="store_true", help="list backups instead")

    commands.add_parser(
        "scheduled-run",
        help="run one scheduler cycle now: saved searches, backoff and notifications",
    )
    return parser


def _database_ready(engine: Engine) -> bool:
    if inspect(engine).has_table(UserPreferences.__table__.name):  # type: ignore[attr-defined]
        return True
    print("Database is not initialised. Run: uv run alembic upgrade head", file=sys.stderr)
    return False


def _print_rescore(result: RescoreResult) -> None:
    print(f"scored {result.scored} jobs, {result.passed} pass your filters")


def _print_enrichment(summary: EnrichSummary) -> None:
    print(
        f"enrichment: {summary.companies_created} new companies, "
        f"{summary.companies_looked_up} looked up on Companies House, "
        f"{summary.jobs_extracted} jobs and {summary.companies_summarised} companies via LLM "
        f"({summary.llm_calls} calls, ${summary.llm_spent_this_month_usd:.2f} spent this month)"
    )
    for note in summary.notes:
        print(f"  {note}")


async def _enrich(engine: Engine) -> int:
    async with http_client() as client:
        with Session(engine) as session:
            prefs = load_preferences(session)
            rescore_jobs(session, prefs, utcnow())
            summary = await enrich_all(session, client, get_settings(), utcnow())
            _print_enrichment(summary)
            _print_rescore(rescore_jobs(session, prefs, utcnow()))
    return 0


def _email_check(days: int, save: Path | None) -> int:
    try:
        mailbox = build_mailbox(get_settings())
    except SourceNotConfiguredError as exc:
        print(f"{exc}. Add the IMAP_* settings to .env.", file=sys.stderr)
        return 2
    try:
        raw_messages = asyncio.run(mailbox.fetch_since(utcnow().date() - timedelta(days=days)))
    except SourceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"{len(raw_messages)} message(s) in the last {days} days")
    for number, raw in enumerate(raw_messages, 1):
        parsed = parse_email(raw)
        board = parsed.board or "not an alert"
        print(
            f"\n[{board}] {parsed.received_at:%Y-%m-%d %H:%M} {parsed.subject!r}: "
            f"{len(parsed.jobs)} job(s)"
        )
        for job in parsed.jobs:
            where = f" | {job.location}" if job.location else ""
            extra = f" | {job.snippet}" if job.snippet else ""
            print(f"  {job.title} | {job.company}{where}{extra}\n    {job.url}")
        if save is not None:
            save.mkdir(parents=True, exist_ok=True)
            (save / f"{number:03d}-{parsed.board or 'other'}.eml").write_bytes(raw)
    if save is not None:
        print(
            f"\nsaved raw emails to {save}: they contain your name and address, so redact "
            "before committing any as test fixtures"
        )
    return 0


def _report(summary: IngestSummary) -> int:
    succeeded: list[bool] = []
    for outcome in summary.outcomes:
        if outcome.run_id is None:
            print(f"{outcome.source}: skipped, {outcome.error}", file=sys.stderr)
            continue
        succeeded.append(outcome.status is IngestStatus.succeeded)
        print(
            f"{outcome.source}/{outcome.search}: {outcome.status} (run #{outcome.run_id}) - "
            f"fetched {outcome.fetched}, new {outcome.new}, merged {outcome.merged}, "
            f"updated {outcome.updated}"
        )
        if outcome.status is not IngestStatus.succeeded:
            print(f"  error: {outcome.error}", file=sys.stderr)
    if summary.enrichment is not None:
        _print_enrichment(summary.enrichment)
    if summary.rescore is not None:
        _print_rescore(summary.rescore)

    if not succeeded:
        return 2
    return 0 if all(succeeded) else 1


async def _ingest(args: argparse.Namespace, engine: Engine) -> int:
    names = list(SOURCE_NAMES) if args.source == "all" else [args.source]

    async with exclusive_ingest(get_settings()) as acquired:
        if not acquired:
            print("Another fetch is running (in this or another process).", file=sys.stderr)
            return 2
        async with http_client() as client:
            return await _ingest_locked(args, engine, client, names)


async def _ingest_locked(
    args: argparse.Namespace, engine: Engine, client: httpx.AsyncClient, names: list[str]
) -> int:
    with Session(engine) as session:
        searches = (
            [
                SavedSearch(
                    name="cli",
                    keywords=args.keywords,
                    location=args.location,
                    distance_miles=args.distance,
                    min_salary=args.min_salary,
                )
            ]
            if args.keywords
            else load_preferences(session).searches
        )
        summary = await ingest_sources(
            session,
            client,
            get_settings(),
            names,
            searches,
            trigger="cli",
            since_days=args.since_days,
        )
    return _report(summary)


async def _notify(test: bool, engine: Engine) -> int:
    settings = get_settings()
    async with http_client() as client:
        notifier = build_notifier(settings, client)
        if notifier is None:
            print("NTFY_TOPIC is not set. Add it to .env.", file=sys.stderr)
            return 2
        if test:
            await notifier.send(
                Notification(
                    title="Job Finder test",
                    message="Notifications are working.",
                    click=settings.app_url,
                    tags=["white_check_mark"],
                )
            )
            print("test notification sent")
            return 0
        with Session(engine) as session:
            sent = await notify_new_matches(
                session, notifier, settings.notify_min_score, settings.app_url, utcnow()
            )
    print(f"notified {sent} new match{'es' if sent != 1 else ''}")
    return 0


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

    async with http_client() as client:
        with Session(engine) as session:
            geocoder = CachedGeocoder(session, PostcodesIoGeocoder(client))
            try:
                _, result = await update_preferences(session, prefs, geocoder, utcnow())
            except ValueError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
    print(f"saved preferences from {path}")
    _print_rescore(result)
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


def _backup(settings: Settings, list_only: bool) -> int:
    if list_only:
        backups = list_backups(settings.backup_dir)
        for item in backups:
            print(
                f"{item.taken_at:%Y-%m-%d %H:%M} UTC  {item.size_bytes / 1e6:6.1f} MB  {item.path}"
            )
        if not backups:
            print(f"no backups in {settings.backup_dir}")
        return 0
    try:
        made = backup_database(
            settings.database_url, settings.backup_dir, settings.backup_keep, utcnow()
        )
    except ValueError as exc:
        print(f"backup failed: {exc}", file=sys.stderr)
        return 1
    print(f"backed up to {made.path} ({made.size_bytes / 1e6:.1f} MB)")
    return 0


def _serve(settings: Settings, host: str, port: int) -> int:
    import uvicorn

    from jobfinder.site import create_site, upgrade_database

    # Nobody watches a background process's console, so always keep a log file.
    log_file = settings.log_file or DEFAULT_LOG_FILE
    configure_logging(settings.log_level, settings.log_format, log_file)
    try:
        site = create_site(settings.frontend_dist)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 2
    upgrade_database()
    print(f"Job Finder on http://{host}:{port} (log: {log_file})")
    # log_config=None: uvicorn's loggers propagate to ours (stderr and the file).
    uvicorn.run(site, host=host, port=port, log_config=None, access_log=False)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format, settings.log_file)
    if args.command == "serve":
        return _serve(settings, args.host, args.port)
    engine = get_engine()
    if not _database_ready(engine):
        return 2

    if args.command == "backup":
        return _backup(settings, args.list)
    if args.command == "ingest":
        return asyncio.run(_ingest(args, engine))
    if args.command == "email-check":
        return _email_check(args.days, args.save)
    if args.command == "enrich":
        return asyncio.run(_enrich(engine))
    if args.command == "notify":
        return asyncio.run(_notify(args.test, engine))
    if args.command == "scheduled-run":
        summary = asyncio.run(scheduled_ingest())
        if summary is None:
            print("Another fetch is running, or the cycle failed (see the log).", file=sys.stderr)
            return 2
        return _report(summary)
    if args.command == "preferences" and args.action == "load":
        prefs = _read_preferences(args.file)
        return 2 if prefs is None else asyncio.run(_load_preferences(prefs, args.file, engine))
    with Session(engine) as session:
        if args.command == "preferences":
            print(json.dumps(load_preferences(session).model_dump(mode="json"), indent=2))
        elif args.command == "rescore":
            _print_rescore(rescore_jobs(session, load_preferences(session), utcnow()))
        elif args.command == "top":
            _show_top(session, args.limit, args.all)
    return 0
