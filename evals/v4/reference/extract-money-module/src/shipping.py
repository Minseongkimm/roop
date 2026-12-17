"""Shipping quotes."""

from __future__ import annotations

from src.money import round_half_up

RATES: dict[str, tuple[int, int]] = {"domestic": (500, 100), "intl": (1500, 400)}
FUEL_PERCENT: int = 7


def shipping_cost(weight_g: int, zone: str) -> int:
    if zone not in RATES:
        raise ValueError("unknown zone")
    base, per_step = RATES[zone]
    steps: int = max(0, -(-weight_g // 500) - 1)
    cost: int = base + per_step * steps
    return cost + round_half_up(cost * FUEL_PERCENT, 100)
