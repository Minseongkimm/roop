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

from datetime import timedelta
from src.duration import parse_duration

class TestDurationParse(unittest.TestCase):
    def test_compact_and_iso(self) -> None:
        self.assertEqual(parse_duration("2h30m"), timedelta(hours=2, minutes=30))
        self.assertEqual(parse_duration("90m"), timedelta(minutes=90))
        self.assertEqual(parse_duration("1d2h"), timedelta(days=1, hours=2))
        self.assertEqual(parse_duration("PT15M"), timedelta(minutes=15))
        self.assertEqual(parse_duration("P1DT2H"), timedelta(days=1, hours=2))
        self.assertEqual(parse_duration("  45s "), timedelta(seconds=45))

    def test_rejects_bad_values(self) -> None:
        for bad in ["", "P", "PT", "P1Y", "P2W", "P1M", "-2h", "2 hours", "h30m"]:
            with self.assertRaises(ValueError) as caught:
                parse_duration(bad)
            self.assertEqual(str(caught.exception), "invalid duration")


if __name__ == "__main__":
    unittest.main()
