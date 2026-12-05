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

class TestDepositBalance(unittest.TestCase):
    def test_deduct_on_confirm_and_refund_on_cancel(self) -> None:
        service = _service()
        event = _event(service, price=500, capacity=10)
        self.assertEqual(service.credit("Ada@example.com", 2000), 2000)
        self.assertEqual(service.balance("ada@example.com"), 2000)
        booked = service.book(event.id, "ada@example.com", 2)
        self.assertEqual(booked.total_cents, 1000)
        self.assertEqual(service.balance("ada@example.com"), 1000)
        service.cancel(booked.id)
        self.assertEqual(service.balance("ada@example.com"), 2000)

    def test_holds_and_insufficient(self) -> None:
        service = _service()
        event = _event(service, price=500, capacity=10)
        service.credit("ada@example.com", 500)
        held = service.book(event.id, "ada@example.com", 2, hold=True)
        self.assertEqual(service.balance("ada@example.com"), 500)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 2)
        self.assertEqual(str(caught.exception), "insufficient funds")
        self.assertEqual(service.balance("ada@example.com"), 500)
        with self.assertRaises(ValueError):
            service.credit("bob@example.com", 0)


if __name__ == "__main__":
    unittest.main()
