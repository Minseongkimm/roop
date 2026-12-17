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
from src.pricing import quote_stack

class TestCouponStack(unittest.TestCase):
    def test_stack_different_groups_and_min_spend(self) -> None:
        service = _service()
        event = _event(service, price=1000, capacity=10)
        service.add_coupon(Coupon(code="P10", kind="percent", amount=10, group="percent"))
        service.add_coupon(Coupon(code="A100", kind="amount", amount=100, group="amount", min_spend_cents=1500))
        # 2 tickets = 2000, amount then? order is listed: P10 then A100
        # 2000 - 10% = 1800, then -100 = 1700. min spend 1500 ok.
        booking = service.book(event.id, "ada@example.com", 2, coupon_code="P10,A100")
        self.assertEqual(booking.total_cents, 1700)
        self.assertEqual(service.store.get_coupon("P10").used, 1)

    def test_group_conflict_exhausted_and_unknown(self) -> None:
        service = _service()
        event = _event(service, price=1000, capacity=10)
        service.add_coupon(Coupon(code="P10", kind="percent", amount=10, group="sale"))
        service.add_coupon(Coupon(code="P20", kind="percent", amount=20, group="sale"))
        service.add_coupon(Coupon(code="ONCE", kind="amount", amount=50, usage_limit=1))
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 1, coupon_code="P10,P20")
        self.assertEqual(str(caught.exception), "coupon group conflict")
        service.book(event.id, "ada@example.com", 1, coupon_code="ONCE")
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1, coupon_code="ONCE")
        self.assertEqual(str(caught.exception), "coupon exhausted")
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "cia@example.com", 1, coupon_code="NOPE")
        self.assertEqual(str(caught.exception), "unknown coupon")
        cheap = _event(service, title="Cheap", slug="cheap", price=100, capacity=10)
        service.add_coupon(Coupon(code="BIG", kind="amount", amount=10, min_spend_cents=500))
        with self.assertRaises(ValueError) as caught:
            service.book(cheap.id, "ada@example.com", 1, coupon_code="BIG")
        self.assertEqual(str(caught.exception), "coupon min spend")


if __name__ == "__main__":
    unittest.main()
