from __future__ import annotations

from src.discounts import discount_cents
from src.tax import tax_cents


def checkout_total(items, country, coupon=None):
    subtotal = 0
    for price, qty in items:
        subtotal += price * qty
    taxable = subtotal - discount_cents(subtotal, coupon)
    return taxable + tax_cents(taxable, country)
