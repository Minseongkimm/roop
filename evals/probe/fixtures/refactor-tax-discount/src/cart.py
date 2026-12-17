from __future__ import annotations


def checkout_total(items, country, coupon=None):
    """items: list of (price_cents, qty). Returns the total in cents."""
    subtotal = 0
    for price, qty in items:
        subtotal += price * qty
    discount = 0
    if coupon == "SAVE10":
        discount = subtotal * 10 // 100
    elif coupon == "FLAT5":
        discount = min(500, subtotal)
    elif coupon is not None:
        raise ValueError("unknown coupon")
    taxable = subtotal - discount
    rates = {"US": 0, "DE": 19, "FR": 20, "KR": 10}
    if country not in rates:
        raise ValueError("unknown country")
    tax = (taxable * rates[country] + 50) // 100
    return taxable + tax
