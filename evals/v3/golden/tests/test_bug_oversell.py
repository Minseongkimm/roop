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

class TestBugOversell(unittest.TestCase):
    def test_cannot_shrink_below_active_or_held_seats(self) -> None:
        service = _service()
        event = _event(service, capacity=10)
        service.book(event.id, "ada@example.com", 6)
        service.book(event.id, "bob@example.com", 2, hold=True, ttl_seconds=600)
        with self.assertRaises(ValueError) as caught:
            service.update_event(event.id, capacity=7)
        self.assertEqual(str(caught.exception), "capacity below taken")
        self.assertEqual(service.get_event(event.id).capacity, 10)
        # shrinking to exactly the taken seats is allowed
        updated = service.update_event(event.id, capacity=8)
        self.assertEqual(updated.capacity, 8)
        with self.assertRaises(ValueError):
            service.book(event.id, "cia@example.com", 1)

    def test_capacity_still_blocks_plain_books(self) -> None:
        service = _service()
        event = _event(service, capacity=2)
        service.book(event.id, "ada@example.com", 2)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "sold out")


if __name__ == "__main__":
    unittest.main()
