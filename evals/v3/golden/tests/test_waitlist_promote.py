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

from src.models import WaitlistEntry

class TestWaitlistPromote(unittest.TestCase):
    def test_cancel_promotes_fifo_and_skips_too_large(self) -> None:
        service = _service()
        event = _event(service, capacity=5, price=100)
        first = service.book(event.id, "owner@example.com", 5)
        a = service.join_waitlist(event.id, "ada@example.com", 3)
        b = service.join_waitlist(event.id, "bob@example.com", 4)
        c = service.join_waitlist(event.id, "cia@example.com", 2)
        self.assertEqual(a.status, "waiting")
        service.cancel(first.id)
        # remaining 5: ada(3) fits, bob(4) does not, cia(2) fits in leftover 2
        self.assertEqual(service.get_waitlist_status(a.id) if hasattr(service, "get_waitlist_status") else service.store.get_waitlist(a.id).status, "promoted")
        self.assertEqual(service.store.get_waitlist(b.id).status, "waiting")
        self.assertEqual(service.store.get_waitlist(c.id).status, "promoted")
        emails = [row.email for row in service.list_bookings(event.id) if row.status == "confirmed"]
        self.assertEqual(sorted(emails), ["ada@example.com", "cia@example.com"])
        self.assertEqual(service.taken(event.id), 5)

    def test_rejects_bad_quantity(self) -> None:
        service = _service()
        event = _event(service)
        with self.assertRaises(ValueError):
            service.join_waitlist(event.id, "ada@example.com", 0)
        with self.assertRaises(ValueError):
            service.join_waitlist(event.id, "ada@example.com", True)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
