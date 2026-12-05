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

class TestReservationHold(unittest.TestCase):
    def test_hold_uses_capacity_then_expires(self) -> None:
        service = _service()
        event = _event(service, capacity=2, price=500)
        held = service.book(event.id, "ada@example.com", 2, hold=True, ttl_seconds=60)
        self.assertEqual(held.status, "held")
        self.assertEqual(service.taken(event.id), 2)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "sold out")
        service.clock.advance(60)
        self.assertEqual(service.taken(event.id), 0)
        self.assertEqual(service.get_booking(held.id).status, "expired")
        late = service.book(event.id, "bob@example.com", 2)
        self.assertEqual(late.status, "confirmed")

    def test_confirm_and_reject_late_confirm(self) -> None:
        service = _service()
        event = _event(service, capacity=3)
        held = service.book(event.id, "ada@example.com", 1, hold=True, ttl_seconds=30)
        confirmed = service.confirm(held.id)
        self.assertEqual(confirmed.status, "confirmed")
        self.assertEqual(confirmed.paid_cents, confirmed.total_cents)
        with self.assertRaises(ValueError) as caught:
            service.confirm(confirmed.id)
        self.assertEqual(str(caught.exception), "not held")
        late = service.book(event.id, "bob@example.com", 1, hold=True, ttl_seconds=10)
        service.clock.advance(10)
        with self.assertRaises(ValueError) as caught:
            service.confirm(late.id)
        self.assertEqual(str(caught.exception), "hold expired")


if __name__ == "__main__":
    unittest.main()
