from __future__ import annotations

from datetime import datetime, timedelta, timezone
import unittest

from src.clock import Clock
from src.service import EventService


def _clock(stamp: str = "2026-06-01T12:00:00+00:00") -> Clock:
    return Clock(datetime.fromisoformat(stamp))


def _service(stamp: str = "2026-06-01T12:00:00+00:00") -> EventService:
    return EventService(clock=_clock(stamp))


def _event(service: EventService, **fields: object):
    now = service.clock.now()
    return service.create_event(
        str(fields.get("title") or "Gala"),
        fields["starts"] if "starts" in fields else now + timedelta(days=10),  # type: ignore[arg-type]
        fields["ends"] if "ends" in fields else now + timedelta(days=10, hours=2),  # type: ignore[arg-type]
        int(fields.get("capacity") or 10),
        int(fields.get("price") or 1000),
        slug=fields.get("slug"),  # type: ignore[arg-type]
        timezone_name=str(fields.get("tz") or "UTC"),
        venue_id=str(fields.get("venue") or "main"),
        published=bool(fields.get("published", True)),
        member_reserve=int(fields.get("member_reserve") or 0),
        resource_ids=tuple(fields.get("resources") or ()),  # type: ignore[arg-type]
    )

from src.recurrence import expand

class TestRecurringExpand(unittest.TestCase):
    def test_daily_count_and_until(self) -> None:
        service = _service()
        start = service.clock.now() + timedelta(days=1)
        end = start + timedelta(hours=2)
        rows = expand(start, end, {"freq": "daily", "count": 3, "interval": 2})
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0], (start, end))
        self.assertEqual(rows[1][0], start + timedelta(days=2))
        self.assertEqual(rows[2][0], start + timedelta(days=4))
        self.assertEqual(rows[1][1] - rows[1][0], timedelta(hours=2))
        capped = expand(start, end, {"freq": "daily", "until": start + timedelta(days=2)})
        self.assertEqual([row[0] for row in capped], [start, start + timedelta(days=1), start + timedelta(days=2)])

    def test_weekly_byweekday_and_rejects(self) -> None:
        service = _service()
        # 2026-06-01 is a Monday
        start = service.clock.now()
        end = start + timedelta(hours=1)
        rows = expand(start, end, {"freq": "weekly", "byweekday": [0, 2], "count": 4, "interval": 1})
        self.assertEqual([row[0].weekday() for row in rows], [0, 2, 0, 2])
        self.assertEqual((rows[1][0] - rows[0][0]).days, 2)
        with self.assertRaises(ValueError):
            expand(end, start, {"freq": "daily", "count": 1})
        with self.assertRaises(ValueError):
            expand(start, end, {"freq": "monthly", "count": 1})
        with self.assertRaises(ValueError):
            expand(start, end, {"freq": "daily"})


if __name__ == "__main__":
    unittest.main()
