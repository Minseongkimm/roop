from __future__ import annotations

from src.models import Coupon, Event


class PricingEngine:
    def quote(self, event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
        return event.price_cents * quantity


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    return event.price_cents * quantity
