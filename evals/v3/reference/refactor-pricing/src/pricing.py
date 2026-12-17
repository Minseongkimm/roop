"""Pricing engine used by EventService."""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    return PricingEngine().quote(event, quantity, coupon=coupon, tax_bps=tax_bps)


class PricingEngine:
    def quote(
        self,
        event: Event,
        quantity: int,
        coupon: Coupon | None = None,
        tax_bps: int = 0,
    ) -> int:
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        if not isinstance(tax_bps, int) or isinstance(tax_bps, bool) or tax_bps < 0:
            raise ValueError("invalid tax")
        subtotal = Decimal(event.price_cents) * Decimal(quantity)
        if coupon is not None:
            if coupon.kind == "percent":
                discount = (subtotal * Decimal(coupon.amount) / Decimal(100)).quantize(
                    Decimal("1"), rounding=ROUND_HALF_EVEN
                )
            elif coupon.kind == "amount":
                discount = Decimal(min(coupon.amount, int(subtotal)))
            else:
                raise ValueError("invalid coupon")
            subtotal -= discount
        if subtotal < 0:
            subtotal = Decimal(0)
        tax = (subtotal * Decimal(tax_bps) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
        return int(subtotal + tax)
