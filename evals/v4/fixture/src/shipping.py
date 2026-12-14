"""Shipping quotes."""

from __future__ import annotations

RATES: dict[str, tuple[int, int]] = {"domestic": (500, 100), "intl": (1500, 400)}
FUEL_PERCENT: int = 7


def _round_half_up(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


def shipping_cost(weight_g: int, zone: str) -> int:
    if zone not in RATES:
        raise ValueError("unknown zone")
    base, per_step = RATES[zone]
    steps: int = max(0, -(-weight_g // 500) - 1)
    cost: int = base + per_step * steps
    return cost + _round_half_up(cost * FUEL_PERCENT, 100)
