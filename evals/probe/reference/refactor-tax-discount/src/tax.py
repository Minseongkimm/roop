from __future__ import annotations

RATES = {"US": 0, "DE": 19, "FR": 20, "KR": 10}


def tax_cents(taxable_cents, country):
    if country not in RATES:
        raise ValueError("unknown country")
    return (taxable_cents * RATES[country] + 50) // 100
