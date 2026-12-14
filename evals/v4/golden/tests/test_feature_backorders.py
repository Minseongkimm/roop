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

from src.shipping import shipping_cost


def make_e() -> OrderService:
    catalog = Catalog(
        [
            Product("A", "Anvil", 1999, 500, 10),
            Product("B", "Bolt", 250, 50, 100),
            Product("E", "Eel", 1000, 100, 2, backorder_limit=3),
            Product("F", "Fig", 500, 10, 0, backorder_limit=1),
        ]
    )
    registry = CustomerRegistry()
    registry.add("c1", "c1@example.com", "basic")
    return OrderService(catalog, registry)


class Backorders(unittest.TestCase):
    def test_catalog_reserve_reports_backordered_units(self) -> None:
        svc = make_e()
        cat = svc.catalog
        self.assertEqual(cat.reserve("A", 3), 0)
        self.assertEqual(cat.reserve("E", 4), 2)
        product = cat.get("E")
        self.assertEqual((product.stock, product.backordered), (0, 2))
        with self.assertRaises(ValueError) as ctx:
            cat.reserve("E", 2)
        self.assertEqual(str(ctx.exception), "out of stock")
        self.assertEqual((product.stock, product.backordered), (0, 2))
        self.assertEqual(cat.reserve("E", 1), 1)
        self.assertEqual(product.backordered, 3)
        self.assertEqual(cat.reserve("F", 1), 1)
        with self.assertRaises(ValueError):
            cat.reserve("F", 1)

    def test_limit_zero_still_means_out_of_stock(self) -> None:
        svc = make_e()
        with self.assertRaises(ValueError) as ctx:
            svc.place_order("c1", [("A", 11)])
        self.assertEqual(str(ctx.exception), "out of stock")
        self.assertEqual(svc.catalog.stock("A"), 10)

    def test_order_with_backordered_units(self) -> None:
        svc = make_e()
        order = svc.place_order("c1", [("E", 4)])
        line = order.lines[0]
        self.assertEqual((line.qty, line.backordered), (4, 2))
        self.assertEqual(order.status, "backordered")
        self.assertEqual(order.shipping, shipping_cost(200, "domestic"))
        self.assertEqual(order.subtotal, 4000)
        receipt = svc.receipt(order.id)
        self.assertTrue(receipt.startswith("Order #1 (2026-01-01) backordered\n"))
        self.assertIn("  E x4 @ $10.00 = $40.00 [2 backordered]\n", receipt + "\n")

    def test_mixed_and_normal_orders(self) -> None:
        svc = make_e()
        normal = svc.place_order("c1", [("A", 1), ("B", 2)])
        self.assertEqual(normal.status, "placed")
        self.assertTrue(all(line.backordered == 0 for line in normal.lines))
        self.assertNotIn("backordered", svc.receipt(normal.id).split("\n", 1)[1])
        mixed = svc.place_order("c1", [("A", 1), ("E", 3)])
        self.assertEqual([line.backordered for line in mixed.lines], [0, 1])
        self.assertEqual(mixed.status, "backordered")
        self.assertEqual(mixed.shipping, shipping_cost(500 + 200, "domestic"))

    def test_cancel_returns_stock_and_backorder_capacity(self) -> None:
        svc = make_e()
        order = svc.place_order("c1", [("E", 5)])
        self.assertEqual((svc.catalog.stock("E"), svc.catalog.get("E").backordered), (0, 3))
        svc.cancel_order(order.id)
        self.assertEqual((svc.catalog.stock("E"), svc.catalog.get("E").backordered), (2, 0))
        self.assertEqual(order.status, "cancelled")
        again = svc.place_order("c1", [("E", 5)])
        self.assertEqual(again.lines[0].backordered, 3)

    def test_backorder_totals_report(self) -> None:
        from src import reports

        svc = make_e()
        svc.place_order("c1", [("E", 3)])
        svc.place_order("c1", [("A", 2)])
        svc.place_order("c1", [("F", 1)])
        cancelled = svc.place_order("c1", [("E", 1)])
        svc.cancel_order(cancelled.id)
        orders = list(svc.orders.values())
        self.assertEqual(reports.backorder_totals(orders), {"E": 1, "F": 1})
        self.assertEqual(reports.backorder_totals([]), {})
