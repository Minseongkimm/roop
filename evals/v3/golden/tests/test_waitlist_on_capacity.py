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

from src.models import Booking, WaitlistEntry

class TestWaitlistOnCapacity(unittest.TestCase):
    def test_waitlist_only_when_full(self) -> None:
        service = _service()
        event = _event(service, capacity=2)
        first = service.book(event.id, "ada@example.com", 1, waitlist=True)
        self.assertIsInstance(first, Booking)
        self.assertEqual(first.status, "confirmed")
        overflow = service.book(event.id, "bob@example.com", 2, waitlist=True)
        self.assertIsInstance(overflow, WaitlistEntry)
        self.assertEqual(overflow.status, "waiting")
        self.assertEqual(overflow.quantity, 2)
        self.assertEqual(service.taken(event.id), 1)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "cia@example.com", 2, waitlist=False)
        self.assertEqual(str(caught.exception), "sold out")
        leftover = service.book(event.id, "dan@example.com", 1, waitlist=True)
        self.assertIsInstance(leftover, Booking)


if __name__ == "__main__":
    unittest.main()
