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

from src.models import Coupon
from src.pricing import PricingEngine

class TestRefactorPricing(unittest.TestCase):
    def test_engine_tax_matches_book_and_preview(self) -> None:
        service = EventService(clock=_clock(), tax_bps=1000)
        event = _event(service, price=1000)
        preview = service.preview_quote(event.id, 2)
        booking = service.book(event.id, "ada@example.com", 2)
        self.assertEqual(preview, 2200)
        self.assertEqual(booking.total_cents, 2200)
        self.assertEqual(preview, booking.total_cents)
        default = EventService(clock=_clock())
        plain = _event(default, price=1000)
        booked = default.book(plain.id, "ada@example.com", 1)
        self.assertEqual(booked.total_cents, 1000)
        self.assertEqual(default.preview_quote(plain.id, 1), 1000)
        engine = PricingEngine()
        default.store.put_coupon(Coupon(code="TENTH", kind="percent", amount=10))
        self.assertEqual(engine.quote(plain, 1, coupon=default.store.get_coupon("TENTH"), tax_bps=0), 900)


if __name__ == "__main__":
    unittest.main()
