"""Sales reports over placed orders."""

from __future__ import annotations

from src.catalog import Catalog
from src.models import Order


def _round_half_up(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


def fmt_money(cents: int) -> str:
    sign: str = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}${cents // 100}.{cents % 100:02d}"


def daily_totals(orders: list[Order]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status == "cancelled":
            continue
        totals[order.day] = totals.get(order.day, 0) + order.total
    return dict(sorted(totals.items()))


def product_totals(orders: list[Order]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status == "cancelled":
            continue
        for line in order.lines:
            totals[line.sku] = totals.get(line.sku, 0) + line.line_cents
    return dict(sorted(totals.items()))


def customer_totals(orders: list[Order]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status == "cancelled":
            continue
        totals[order.cust_id] = totals.get(order.cust_id, 0) + order.total
    return dict(sorted(totals.items()))


def top_customers(orders: list[Order], n: int = 3) -> list[tuple[str, int]]:
    ids: list[str] = []
    for order in orders:
        if order.status != "cancelled" and order.cust_id not in ids:
            ids.append(order.cust_id)
    ranked: list[tuple[str, int]] = []
    for cust_id in ids:
        total: int = 0
        for order in orders:
            if order.status != "cancelled" and order.cust_id == cust_id:
                total += order.total
        ranked.append((cust_id, total))
    ranked.sort(key=lambda pair: (-pair[1], pair[0]))
    return ranked[:n]


def render_report(orders: list[Order]) -> str:
    live: list[Order] = [order for order in orders if order.status != "cancelled"]
    revenue: int = sum(order.total for order in live)
    average: int = _round_half_up(revenue, len(live)) if live else 0
    rows: list[str] = [f"Orders: {len(live)}", f"Revenue: {fmt_money(revenue)}", f"Average: {fmt_money(average)}"]
    for day, total in daily_totals(orders).items():
        rows.append(f"  {day}: {fmt_money(total)}")
    return "\n".join(rows)


def component_totals(orders: list[Order], catalog: Catalog) -> dict[str, int]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status == "cancelled":
            continue
        for line in order.lines:
            product = catalog.get(line.sku)
            parts = product.components or ((line.sku, 1),)
            for part, need in parts:
                totals[part] = totals.get(part, 0) + need * line.qty
    return dict(sorted(totals.items()))
