from __future__ import annotations

import re


class ValidationError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))
        self.errors = list(errors)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate_order(order):
    if not isinstance(order, dict):
        raise ValidationError([("order", "invalid")])
    errors = []
    order_id = order.get("id")
    if not isinstance(order_id, str) or not order_id.strip():
        errors.append(("id", "required" if order_id in (None, "") or (isinstance(order_id, str)) else "invalid"))
    email = order.get("email")
    clean_email = None
    if email in (None, ""):
        errors.append(("email", "required"))
    elif not isinstance(email, str):
        errors.append(("email", "invalid"))
    else:
        clean_email = email.strip().lower()
        local, _, domain = clean_email.partition("@")
        if clean_email.count("@") != 1 or not local or "." not in domain:
            errors.append(("email", "invalid"))
    items = order.get("items")
    clean_items = []
    if not isinstance(items, list) or not items:
        errors.append(("items", "required"))
    else:
        for index, item in enumerate(items):
            prefix = f"items[{index}]"
            if not isinstance(item, dict):
                errors.append((prefix, "invalid"))
                continue
            sku = item.get("sku")
            qty = item.get("qty")
            price = item.get("price_cents")
            if not isinstance(sku, str) or not sku.strip():
                errors.append((f"{prefix}.sku", "required"))
            if not _is_int(qty) or qty < 1:
                errors.append((f"{prefix}.qty", "invalid"))
            if not _is_int(price) or price < 0:
                errors.append((f"{prefix}.price_cents", "invalid"))
            clean_items.append({"sku": sku, "qty": qty, "price_cents": price})
    coupon = order.get("coupon")
    clean_coupon = None
    if coupon is not None:
        if not isinstance(coupon, str) or not re.fullmatch(r"[A-Z0-9]{4,12}", coupon.strip().upper()):
            errors.append(("coupon", "invalid"))
        else:
            clean_coupon = coupon.strip().upper()
    if errors:
        raise ValidationError(errors)
    return {
        "id": order_id.strip(),
        "email": clean_email,
        "items": clean_items,
        "coupon": clean_coupon,
        "total_cents": sum(item["qty"] * item["price_cents"] for item in clean_items),
    }
