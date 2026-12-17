from __future__ import annotations


def discount_cents(subtotal_cents, coupon):
    if coupon is None:
        return 0
    if coupon == "SAVE10":
        return subtotal_cents * 10 // 100
    if coupon == "FLAT5":
        return min(500, subtotal_cents)
    raise ValueError("unknown coupon")
