"""Locks shared between processes (the always-on server, a dev server, the CLI) that use the
same database. An OS file lock is released when its process exits, even after a crash, so a
lock can never go stale.
"""

import os
import sys
import tempfile
from pathlib import Path
from types import TracebackType
from typing import Self

from jobfinder.core.backup import sqlite_path

if sys.platform == "win32":
    import msvcrt

    def _try_lock(fd: int) -> bool:
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


class FileLock:
    """A non-blocking exclusive lock on a file. Not re-entrant."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    @property
    def held(self) -> bool:
        """Whether this object holds the lock."""
        return self._fd is not None

    def acquire(self) -> bool:
        """Take the lock if nobody else has it. Returns whether it was taken."""
        if self._fd is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        os.lseek(fd, 0, os.SEEK_SET)
        if not _try_lock(fd):
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            _unlock(fd)
        finally:
            os.close(fd)

    def is_locked_elsewhere(self) -> bool:
        """Probe: is the lock held by another process (or another FileLock)?"""
        if self._fd is not None:
            return False
        if not self.acquire():
            return True
        self.release()
        return False

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()


def lock_path(database_url: str, name: str) -> Path:
    """Beside the database file, so every process using that database shares the lock.
    In-memory or non-SQLite databases get a per-URL file in the temp directory."""
    try:
        db = sqlite_path(database_url)
    except ValueError:
        safe = "".join(ch if ch.isalnum() else "_" for ch in database_url)[-60:]
        return Path(tempfile.gettempdir()) / f"jobfinder-{safe}.{name}.jobfinder-lock"
    return db.parent / f"{db.name}.{name}.jobfinder-lock"
