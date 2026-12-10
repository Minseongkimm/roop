"""Expand simple recurring event windows."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def expand(start: datetime, end: datetime, rule: dict[str, Any]) -> list[tuple[datetime, datetime]]:
    if end <= start:
        raise ValueError("invalid window")
    freq = str(rule.get("freq") or "")
    if freq not in {"daily", "weekly"}:
        raise ValueError("invalid rule")
    interval = int(rule.get("interval") or 1)
    if interval < 1:
        raise ValueError("invalid rule")
    count = rule.get("count")
    until = rule.get("until")
    if count is None and until is None:
        raise ValueError("invalid rule")
    if count is not None:
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise ValueError("invalid rule")
    span = end - start
    starts: list[datetime] = []
    if freq == "daily":
        cursor = start
        while True:
            if until is not None and cursor > until:
                break
            starts.append(cursor)
            if count is not None and len(starts) >= count:
                break
            cursor = cursor + timedelta(days=interval)
    else:
        weekdays = rule.get("byweekday")
        if weekdays is None:
            weekdays = [start.weekday()]
        wanted = {int(day) for day in weekdays}
        if not wanted or any(day < 0 or day > 6 for day in wanted):
            raise ValueError("invalid rule")
        cursor = start
        # include start only if its weekday is wanted
        guard = 0
        while True:
            if until is not None and cursor > until:
                break
            if cursor.weekday() in wanted and cursor >= start:
                starts.append(cursor)
                if count is not None and len(starts) >= count:
                    break
            cursor = cursor + timedelta(days=1)
            guard += 1
            if guard > 366 * 5:
                raise ValueError("invalid rule")
            # weekly interval: after completing a week, skip (interval-1) weeks?
            # Advance day by day but only keep dates whose week offset matches.
        # Recompute with interval
        starts = []
        cursor = start.date()
        origin = start.date()
        steps = 0
        while True:
            if until is not None and datetime.combine(cursor, start.timetz()) > until:
                break
            week_index = (cursor - origin).days // 7
            if cursor >= origin and cursor.weekday() in wanted and week_index % interval == 0:
                instant = datetime.combine(cursor, start.timetz())
                if instant.tzinfo is None:
                    instant = instant.replace(tzinfo=start.tzinfo)
                if instant >= start and (until is None or instant <= until):
                    starts.append(instant)
                    if count is not None and len(starts) >= count:
                        break
            cursor = cursor + timedelta(days=1)
            steps += 1
            if steps > 366 * 5:
                break
    return [(moment, moment + span) for moment in starts]
