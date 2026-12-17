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

class TestRefundRules(unittest.TestCase):
    def test_full_half_and_none(self) -> None:
        service = _service("2026-06-01T12:00:00+00:00")
        now = service.clock.now()
        far = _event(service, title="Far", slug="far", starts=now + timedelta(days=10), ends=now + timedelta(days=10, hours=2), price=1000)
        mid = _event(service, title="Mid", slug="mid", starts=now + timedelta(days=3), ends=now + timedelta(days=3, hours=2), price=1000)
        soon = _event(service, title="Soon", slug="soon", starts=now + timedelta(hours=24), ends=now + timedelta(hours=26), price=1000)
        a = service.book(far.id, "ada@example.com", 2)
        b = service.book(mid.id, "ada@example.com", 2)
        c = service.book(soon.id, "ada@example.com", 2)
        self.assertEqual(service.refund(a.id), 2000)
        self.assertEqual(service.get_booking(a.id).status, "refunded")
        self.assertEqual(service.refund(b.id), 1000)
        self.assertEqual(service.refund(c.id), 0)
        self.assertEqual(service.get_booking(c.id).status, "refunded")
        with self.assertRaises(ValueError) as caught:
            service.refund(a.id)
        self.assertEqual(str(caught.exception), "already refunded")
        held = service.book(far.id, "bob@example.com", 1, hold=True)
        with self.assertRaises(ValueError) as caught:
            service.refund(held.id)
        self.assertEqual(str(caught.exception), "not refundable")


if __name__ == "__main__":
    unittest.main()
