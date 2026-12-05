"""Injectable clock. All instants are timezone-aware UTC unless noted."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone


class Clock:
    def __init__(self, instant: datetime | None = None) -> None:
        self._now: datetime | None = instant

    def now(self) -> datetime:
        if self._now is None:
            return datetime.now(timezone.utc)
        return self._now

    def set(self, instant: datetime) -> None:
        self._now = instant

    def advance(self, seconds: float) -> datetime:
        current: datetime = self.now()
        self._now = current + timedelta(seconds=seconds)
        return self._now
