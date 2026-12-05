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
from src.pricing import quote

class TestMoneyTax(unittest.TestCase):
    def test_bankers_rounding_and_percent_coupon(self) -> None:
        service = _service()
        event = _event(service, price=101)
        coupon = Coupon(code="P", kind="percent", amount=15)
        # 101 * 2 = 202, 15% of 202 = 30.3 -> 30 (HALF_EVEN), taxable 172, tax 8.6% of 172
        # we only test quote(), not book
        self.assertEqual(quote(event, 2, coupon, tax_bps=0), 172)
        # 2.5 -> even; 15% of 15 = 2.25 -> 2
        event2 = _event(service, title="B", slug="b", price=15)
        self.assertEqual(quote(event2, 1, Coupon(code="Q", kind="percent", amount=15)), 13)

    def test_amount_coupon_tax_and_rejects_bool(self) -> None:
        service = _service()
        event = _event(service, price=1000)
        self.assertEqual(quote(event, 1, Coupon(code="A", kind="amount", amount=250), tax_bps=1000), 825)
        # tax of 12.5 -> 12 (half to even)
        event3 = _event(service, title="C", slug="c", price=125)
        self.assertEqual(quote(event3, 1, tax_bps=1000), 137)
        with self.assertRaises(ValueError):
            quote(event, True, tax_bps=0)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            quote(event, 1, tax_bps=True)  # type: ignore[arg-type]
        self.assertEqual(quote(event, 1, Coupon(code="Z", kind="amount", amount=5000)), 0)


if __name__ == "__main__":
    unittest.main()
