"""Price quotes. The fixture only multiplies unit price by quantity."""

from __future__ import annotations

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    del coupon, tax_bps
    return event.price_cents * quantity
