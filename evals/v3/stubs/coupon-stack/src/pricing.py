from __future__ import annotations

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    total = event.price_cents * quantity
    if coupon is not None and coupon.kind == "percent":
        total -= total * coupon.amount // 100
    elif coupon is not None:
        total -= coupon.amount
    return total


def quote_stack(event: Event, quantity: int, coupons: list[Coupon], tax_bps: int = 0) -> int:
    total = event.price_cents * quantity
    for coupon in coupons:
        if coupon.kind == "percent":
            total -= total * coupon.amount // 100
        else:
            total -= coupon.amount
    return total
