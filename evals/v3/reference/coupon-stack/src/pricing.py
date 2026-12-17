"""Price quotes with stacked coupons."""

from __future__ import annotations

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    coupons = [coupon] if coupon is not None else []
    return quote_stack(event, quantity, coupons, tax_bps=tax_bps)


def quote_stack(event: Event, quantity: int, coupons: list[Coupon], tax_bps: int = 0) -> int:
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
        raise ValueError("invalid quantity")
    subtotal = event.price_cents * quantity
    original = subtotal
    seen_groups: set[str] = set()
    for coupon in coupons:
        if coupon.min_spend_cents and original < coupon.min_spend_cents:
            raise ValueError("coupon min spend")
        if coupon.usage_limit and coupon.used >= coupon.usage_limit:
            raise ValueError("coupon exhausted")
        if coupon.group and coupon.group in seen_groups:
            raise ValueError("coupon group conflict")
        if coupon.group:
            seen_groups.add(coupon.group)
        if coupon.kind == "percent":
            if coupon.amount < 0 or coupon.amount > 100:
                raise ValueError("invalid coupon")
            subtotal -= subtotal * coupon.amount // 100
        elif coupon.kind == "amount":
            if coupon.amount < 0:
                raise ValueError("invalid coupon")
            subtotal -= min(coupon.amount, subtotal)
        else:
            raise ValueError("invalid coupon")
    if subtotal < 0:
        subtotal = 0
    tax = subtotal * tax_bps // 10000
    return subtotal + tax
