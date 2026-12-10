"""Naive quote that rounds tax the wrong way and allows bools."""

from __future__ import annotations

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    subtotal = event.price_cents * quantity
    if coupon is not None and coupon.kind == "percent":
        subtotal -= subtotal * coupon.amount // 100
    elif coupon is not None:
        subtotal -= coupon.amount
    tax = (subtotal * tax_bps + 9999) // 10000
    return subtotal + tax
