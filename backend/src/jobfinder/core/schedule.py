"""When scheduled fetches are due. Pure: the scheduler's watchdog asks `due()` every few
minutes, so a slot missed while the PC slept or the app was down runs as soon as it's back.

Two modes:
- fixed local times (INGEST_TIMES="07:30,18:00"): due once per slot that has passed since
  the last cycle started. Several missed slots collapse into one run, because each fetch
  window starts from the source's last success.
- an interval (INGEST_TIMES empty): due when INGEST_INTERVAL_HOURS have passed.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo


def parse_times(spec: str) -> tuple[time, ...]:
    """'07:30, 18:00' -> sorted unique times. Raises ValueError for anything else."""
    found: set[time] = set()
    for part in spec.split(","):
        text = part.strip()
        if not text:
            continue
        try:
            hours, minutes = text.split(":")
            found.add(time(int(hours), int(minutes)))
        except ValueError:
            raise ValueError(f"invalid time {text!r}: use HH:MM, e.g. 07:30") from None
    return tuple(sorted(found))


@dataclass(frozen=True)
class Schedule:
    times: tuple[time, ...]
    tz: ZoneInfo
    interval: timedelta  # used when `times` is empty

    def _slot(self, day: date, at: time) -> datetime:
        return datetime.combine(day, at, tzinfo=self.tz).astimezone(UTC)

    def latest_slot(self, now: datetime) -> datetime | None:
        """The most recent slot at or before `now` (None in interval mode)."""
        if not self.times:
            return None
        today = now.astimezone(self.tz).date()
        candidates = [
            self._slot(day, at) for day in (today - timedelta(days=1), today) for at in self.times
        ]
        return max(slot for slot in candidates if slot <= now)

    def next_slot(self, now: datetime) -> datetime | None:
        """The first slot after `now` (None in interval mode)."""
        if not self.times:
            return None
        today = now.astimezone(self.tz).date()
        candidates = [
            self._slot(day, at) for day in (today, today + timedelta(days=1)) for at in self.times
        ]
        return min(slot for slot in candidates if slot > now)

    def due(self, last_cycle_at: datetime | None, now: datetime) -> bool:
        if last_cycle_at is None:
            return True
        latest = self.latest_slot(now)
        if latest is None:
            return now - last_cycle_at >= self.interval
        return last_cycle_at < latest

    def next_run(self, last_cycle_at: datetime | None, now: datetime) -> datetime:
        """When the next cycle will start (approximately: the watchdog ticks every few minutes)."""
        if self.due(last_cycle_at, now):
            return now
        upcoming = self.next_slot(now)
        if upcoming is not None:
            return upcoming
        assert last_cycle_at is not None  # not due implies a previous cycle
        return last_cycle_at + self.interval

    @property
    def cycle(self) -> timedelta:
        """The shortest gap between cycles, used for backoff and staleness."""
        if not self.times:
            return self.interval
        minutes = [t.hour * 60 + t.minute for t in self.times]
        gaps = [b - a for a, b in pairwise(minutes)]
        gaps.append(minutes[0] + 24 * 60 - minutes[-1])  # wrap round midnight
        return timedelta(minutes=min(gaps))
