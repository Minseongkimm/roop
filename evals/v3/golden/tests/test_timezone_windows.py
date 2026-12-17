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

class TestTimezoneWindows(unittest.TestCase):
    def test_box_office_hours_in_event_zone(self) -> None:
        # 13:00 UTC = 09:00 America/New_York on 2026-03-08 (first day of EDT)
        service = EventService(clock=_clock("2026-03-08T13:00:00+00:00"))
        now = service.clock.now()
        event = service.create_event(
            "Spring Gala",
            now + timedelta(days=2),
            now + timedelta(days=2, hours=2),
            10,
            1000,
            timezone_name="America/New_York",
            slug="spring",
        )
        booked = service.book(event.id, "ada@example.com", 1)
        self.assertEqual(booked.status, "confirmed")
        service.clock.set(__import__("datetime").datetime.fromisoformat("2026-03-08T12:59:00+00:00"))
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "box office closed")
        # 22:00 UTC = 18:00 EDT, exclusive close
        service.clock.set(__import__("datetime").datetime.fromisoformat("2026-03-08T22:00:00+00:00"))
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "box office closed")

    def test_already_started(self) -> None:
        service = EventService(clock=_clock("2026-06-01T16:00:00+00:00"))
        now = service.clock.now()
        event = service.create_event(
            "Started",
            now - timedelta(minutes=1),
            now + timedelta(hours=2),
            10,
            1000,
            timezone_name="UTC",
            slug="started",
        )
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 1)
        self.assertEqual(str(caught.exception), "already started")


if __name__ == "__main__":
    unittest.main()
