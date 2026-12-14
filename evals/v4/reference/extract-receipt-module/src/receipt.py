"""Receipt rendering."""

from __future__ import annotations

from src.models import Order
from src.reports import fmt_money


def render_receipt(order: Order) -> str:
    rows: list[str] = [f"Order #{order.id} ({order.day}) {order.status}"]
    for line in order.lines:
        rows.append(f"  {line.sku} x{line.qty} @ {fmt_money(line.unit_cents)} = {fmt_money(line.line_cents)}")
    rows.append(f"Subtotal: {fmt_money(order.subtotal)}")
    rows.append(f"Discount: -{fmt_money(order.discount)}")
    rows.append(f"Tax: {fmt_money(order.tax)}")
    rows.append(f"Shipping: {fmt_money(order.shipping)}")
    rows.append(f"Total: {fmt_money(order.total)}")
    return "\n".join(rows)
