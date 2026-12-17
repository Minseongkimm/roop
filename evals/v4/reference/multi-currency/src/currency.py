"""Currency conversion and formatting."""

from __future__ import annotations

SYMBOLS: dict[str, str] = {"USD": "$", "EUR": "\u20ac", "KRW": "\u20a9"}
DECIMALS: dict[str, int] = {"USD": 2, "EUR": 2, "KRW": 0}


def convert(usd_cents: int, rate: tuple[int, int]) -> int:
    numerator, denominator = rate
    return (2 * usd_cents * numerator + denominator) // (2 * denominator)


def format_money(cents: int, currency: str) -> str:
    if currency not in SYMBOLS:
        raise ValueError("unknown currency")
    sign: str = "-" if cents < 0 else ""
    cents = abs(cents)
    if DECIMALS[currency] == 0:
        return f"{sign}{SYMBOLS[currency]}{cents}"
    return f"{sign}{SYMBOLS[currency]}{cents // 100}.{cents % 100:02d}"
