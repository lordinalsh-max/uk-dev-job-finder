"""SQLite backups via the online backup API, so they're consistent while the app is running.

Files are named jobfinder-YYYYmmdd-HHMMSS.db (UTC) and pruned to the newest `keep`. To
restore, stop the app and copy a backup over the database file.
"""

import logging
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.engine import make_url

logger = logging.getLogger(__name__)

PREFIX = "jobfinder-"
SUFFIX = ".db"
_STAMP = "%Y%m%d-%H%M%S"


@dataclass(frozen=True)
class Backup:
    path: Path
    taken_at: datetime
    size_bytes: int


def sqlite_path(database_url: str) -> Path:
    """The database file behind a sqlite:/// URL. Raises ValueError for anything else."""
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise ValueError("backups need a file-based SQLite DATABASE_URL")
    return Path(url.database)


def list_backups(directory: Path) -> list[Backup]:
    """Backups in `directory`, newest first. Files not named by us are ignored."""
    if not directory.is_dir():
        return []
    found: list[Backup] = []
    for path in directory.glob(f"{PREFIX}*{SUFFIX}"):
        stamp = path.name.removeprefix(PREFIX).removesuffix(SUFFIX)
        try:
            taken_at = datetime.strptime(stamp, _STAMP).replace(tzinfo=UTC)
        except ValueError:
            continue
        found.append(Backup(path, taken_at, path.stat().st_size))
    return sorted(found, key=lambda backup: backup.taken_at, reverse=True)


def backup_database(database_url: str, directory: Path, keep: int, now: datetime) -> Backup:
    """Copy the live database into `directory`, then delete all but the newest `keep`."""
    source = sqlite_path(database_url)
    if not source.is_file():
        raise ValueError(f"database file not found: {source}")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{PREFIX}{now.astimezone(UTC).strftime(_STAMP)}{SUFFIX}"

    src = sqlite3.connect(source)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()

    backups = list_backups(directory)
    for old in backups[keep:]:
        old.path.unlink(missing_ok=True)
    logger.info(
        "database backed up",
        extra={"backup": target.name, "size_bytes": target.stat().st_size, "kept": keep},
    )
    return next(b for b in backups if b.path == target)
