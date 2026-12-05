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

class TestTicketTransfer(unittest.TestCase):
    def test_accept_changes_email_only_after_accept(self) -> None:
        service = _service()
        event = _event(service)
        booking = service.book(event.id, "ada@example.com", 1)
        pending = service.transfer_booking(booking.id, "bob@example.com", ttl_seconds=60)
        self.assertEqual(pending.status, "pending")
        self.assertEqual(service.get_booking(booking.id).email, "ada@example.com")
        accepted = service.accept_transfer(pending.id)
        self.assertEqual(accepted.email, "bob@example.com")
        self.assertEqual(service.store.get_transfer(pending.id).status, "accepted")
        with self.assertRaises(ValueError):
            service.accept_transfer(pending.id)

    def test_expiry_and_invalid(self) -> None:
        service = _service()
        event = _event(service)
        booking = service.book(event.id, "ada@example.com", 1)
        with self.assertRaises(ValueError) as caught:
            service.transfer_booking(booking.id, "ada@example.com")
        self.assertEqual(str(caught.exception), "invalid transfer")
        held = service.book(event.id, "cia@example.com", 1, hold=True)
        with self.assertRaises(ValueError) as caught:
            service.transfer_booking(held.id, "bob@example.com")
        self.assertEqual(str(caught.exception), "not transferable")
        pending = service.transfer_booking(booking.id, "bob@example.com", ttl_seconds=10)
        service.clock.advance(10)
        with self.assertRaises(ValueError) as caught:
            service.accept_transfer(pending.id)
        self.assertEqual(str(caught.exception), "transfer expired")
        self.assertEqual(service.store.get_transfer(pending.id).status, "expired")
        self.assertEqual(service.get_booking(booking.id).email, "ada@example.com")


if __name__ == "__main__":
    unittest.main()
