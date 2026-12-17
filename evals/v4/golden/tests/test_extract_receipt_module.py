from __future__ import annotations

import unittest
from fractions import Fraction

from src.catalog import Catalog
from src.customers import CustomerRegistry
from src.models import Product
from src.orders import OrderService


def make() -> OrderService:
    catalog = Catalog(
        [
            Product("A", "Anvil", 1999, 500, 10),
            Product("B", "Bolt", 250, 50, 100),
            Product("C", "Crate", 4999, 2000, 5),
            Product("D", "Dye", 333, 20, 50, taxable=False),
        ]
    )
    registry = CustomerRegistry()
    registry.add("c1", "c1@example.com", "basic")
    registry.add("c2", "c2@example.com", "gold")
    registry.add("c3", "c3@example.com", "silver")
    return OrderService(catalog, registry)

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def source(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def top_level_functions(name: str) -> list[str]:
    tree = ast.parse(source(name))
    return [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]


def contains(needle: str, text: str) -> bool:
    return needle in text


def function_sizes(name: str) -> dict[str, int]:
    tree = ast.parse(source(name))
    return {
        node.name: node.end_lineno - node.lineno + 1
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }


def run_scenario():
    from src import reports

    svc = make()
    out = {}
    o1 = svc.place_order("c1", [("A", 2), ("B", 3)], "SAVE10", "domestic", "2026-01-01")
    o2 = svc.place_order("c2", [("C", 1), ("D", 4)], "FIVE", "intl", "2026-01-02")
    o3 = svc.place_order("c3", [("B", 10)], None, "domestic", "2026-01-02")
    o4 = svc.place_order("c2", [("C", 3)], None, "domestic", "2026-01-03")
    out["orders"] = [
        (o.subtotal, o.discount, o.tax, o.shipping, o.total, o.points_earned, o.status)
        for o in (o1, o2, o3, o4)
    ]
    out["points"] = [svc.customers.points(c) for c in ("c1", "c2", "c3")]
    out["receipt"] = svc.receipt(1) + "\n" + svc.receipt(2)
    out["refund"] = svc.refund(1, {"A": 1})
    out["stock"] = [svc.catalog.stock(s) for s in "ABCD"]
    svc.cancel_order(3)
    out["stock2"] = [svc.catalog.stock(s) for s in "ABCD"]
    orders = list(svc.orders.values())
    out["daily"] = reports.daily_totals(orders)
    out["products"] = reports.product_totals(orders)
    out["customers"] = reports.customer_totals(orders)
    out["top"] = reports.top_customers(orders, 2)
    out["report"] = reports.render_report(orders)
    errors = []
    attempts = [
        ("c1", [("Z", 1)], None, "domestic"),
        ("c1", [("A", 0)], None, "domestic"),
        ("c1", [("A", True)], None, "domestic"),
        ("c1", [], None, "domestic"),
        ("c1", [("A", 1)], "NOPE", "domestic"),
        ("c1", [("A", 1)], None, "moon"),
        ("c1", [("C", 9)], None, "domestic"),
        ("nobody", [("A", 1)], None, "domestic"),
    ]
    for who, items, coupon, zone in attempts:
        try:
            svc.place_order(who, items, coupon, zone)
        except ValueError as exc:
            errors.append(str(exc))
    out["errors"] = errors
    return out


EXPECTED_BASELINE = {'orders': [(4748, 475, 380, 749, 5402, 47, 'placed'), (6331, 1133, 400, 3317, 8915, 63, 'placed'), (2500, 125, 200, 535, 3110, 25, 'placed'), (14997, 1500, 1200, 0, 14697, 149, 'placed')], 'points': [47, 212, 25], 'receipt': 'Order #1 (2026-01-01) placed\n  A x2 @ $19.99 = $39.98\n  B x3 @ $2.50 = $7.50\nSubtotal: $47.48\nDiscount: -$4.75\nTax: $3.80\nShipping: $7.49\nTotal: $54.02\nOrder #2 (2026-01-02) placed\n  C x1 @ $49.99 = $49.99\n  D x4 @ $3.33 = $13.32\nSubtotal: $63.31\nDiscount: -$11.33\nTax: $4.00\nShipping: $33.17\nTotal: $89.15', 'refund': 2158, 'stock': [9, 87, 1, 46], 'stock2': [9, 97, 1, 46], 'daily': {'2026-01-01': 5402, '2026-01-02': 8915, '2026-01-03': 14697}, 'products': {'A': 3998, 'B': 750, 'C': 19996, 'D': 1332}, 'customers': {'c1': 5402, 'c2': 23612}, 'top': [('c2', 23612), ('c1', 5402)], 'report': 'Orders: 3\nRevenue: $290.14\nAverage: $96.71\n  2026-01-01: $54.02\n  2026-01-02: $89.15\n  2026-01-03: $146.97', 'errors': ['unknown product', 'quantity must be a positive integer', 'quantity must be a positive integer', 'empty order', 'bad coupon', 'unknown zone', 'out of stock', 'unknown customer']}


class BaselineBehavior(unittest.TestCase):
    def test_existing_behavior_is_unchanged(self) -> None:
        self.assertEqual(run_scenario(), EXPECTED_BASELINE)


class ReceiptModule(unittest.TestCase):
    def test_render_receipt_matches_service(self) -> None:
        from src.receipt import render_receipt

        svc = make()
        order = svc.place_order("c2", [("A", 2), ("D", 3)], "SAVE10", "intl")
        self.assertEqual(render_receipt(order), svc.receipt(order.id))
        self.assertTrue(render_receipt(order).startswith("Order #1 (2026-01-01) placed\n  A x2 @ $19.99 = $39.98"))

    def test_orders_no_longer_formats_receipts(self) -> None:
        text = source("orders.py")
        for marker in ("Subtotal:", "Discount:", "Shipping:", "Total:", "% 100"):
            self.assertFalse(contains(marker, text), f"orders.py still contains {marker!r}")
        self.assertNotIn("_money", top_level_functions("orders.py"))

    def test_receipt_module_reuses_money_formatter_and_has_no_cycle(self) -> None:
        text = source("receipt.py")
        self.assertFalse(contains("// 100", text), "receipt.py has its own money formatter")
        tree = ast.parse(text)
        imported = [
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        ] + [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
        self.assertNotIn("src.orders", imported)
        import subprocess
        import sys

        done = subprocess.run(
            [sys.executable, "-c", "import src.receipt, src.orders"], capture_output=True, text=True
        )
        self.assertEqual(done.returncode, 0, done.stderr)
