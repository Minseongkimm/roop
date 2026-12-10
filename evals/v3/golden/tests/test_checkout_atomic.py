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

class TestCheckoutAtomic(unittest.TestCase):
    def test_all_or_nothing(self) -> None:
        service = _service()
        event = _event(service, capacity=5, price=100)
        rows = service.checkout(
            event.id,
            [("ada@example.com", 2), ("bob@example.com", 2)],
        )
        self.assertEqual([row.email for row in rows], ["ada@example.com", "bob@example.com"])
        self.assertEqual(service.taken(event.id), 4)
        with self.assertRaises(ValueError) as caught:
            service.checkout(event.id, [("cia@example.com", 1), ("dan@example.com", 2)])
        self.assertEqual(str(caught.exception), "sold out")
        emails = [row.email for row in service.list_bookings(event.id) if row.status in {"held", "confirmed"}]
        self.assertEqual(sorted(emails), ["ada@example.com", "bob@example.com"])
        self.assertEqual(service.taken(event.id), 4)

    def test_invalid_quantity_creates_nothing(self) -> None:
        service = _service()
        event = _event(service, capacity=5)
        with self.assertRaises(ValueError):
            service.checkout(event.id, [("ada@example.com", 1), ("bob@example.com", 0)])
        self.assertEqual(service.list_bookings(event.id), [])


if __name__ == "__main__":
    unittest.main()
