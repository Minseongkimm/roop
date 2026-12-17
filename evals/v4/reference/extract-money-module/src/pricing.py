"""Discounts and tax."""

from __future__ import annotations

from src.money import round_half_up

TAX_BPS: int = 800
TIER_BPS: dict[str, int] = {"basic": 0, "silver": 500, "gold": 1000}


def line_tax(line_cents: int, bps: int = TAX_BPS) -> int:
    return round_half_up(line_cents * bps, 10000)


def tier_discount(tier: str, subtotal: int) -> int:
    bps: int = TIER_BPS.get(tier, 0)
    return round_half_up(subtotal * bps, 10000)


def coupon_discount(code: str | None, amount: int) -> int:
    if code is None:
        return 0
    if code == "SAVE10":
        return round_half_up(amount * 1000, 10000)
    if code == "FIVE":
        return min(500, amount)
    raise ValueError("bad coupon")
