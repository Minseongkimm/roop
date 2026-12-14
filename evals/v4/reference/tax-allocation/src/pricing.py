"""Discounts and tax."""

from __future__ import annotations

TAX_BPS: int = 800
TIER_BPS: dict[str, int] = {"basic": 0, "silver": 500, "gold": 1000}


def _round_half_up(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


def line_tax(line_cents: int, bps: int = TAX_BPS) -> int:
    return _round_half_up(line_cents * bps, 10000)


def tier_discount(tier: str, subtotal: int) -> int:
    bps: int = TIER_BPS.get(tier, 0)
    return _round_half_up(subtotal * bps, 10000)


def coupon_discount(code: str | None, amount: int) -> int:
    if code is None:
        return 0
    if code == "SAVE10":
        return _round_half_up(amount * 1000, 10000)
    if code == "FIVE":
        return min(500, amount)
    raise ValueError("bad coupon")


def allocate(total: int, weights: list[int]) -> list[int]:
    if total == 0:
        return [0 for _ in weights]
    whole: int = sum(weights)
    if whole <= 0:
        raise ValueError("no weights")
    parts: list[int] = [total * weight // whole for weight in weights]
    left: int = total - sum(parts)
    ranked: list[int] = sorted(range(len(weights)), key=lambda i: (-(total * weights[i] % whole), i))
    for index in ranked[:left]:
        parts[index] += 1
    return parts
