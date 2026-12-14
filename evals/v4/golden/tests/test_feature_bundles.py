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


class Bundles(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = make()
        self.cat = self.svc.catalog
        self.kit = self.cat.add_bundle("KIT", "Starter kit", {"B": 2, "A": 1}, 2000)

    def test_bundle_product(self) -> None:
        self.assertEqual((self.kit.sku, self.kit.name, self.kit.price_cents), ("KIT", "Starter kit", 2000))
        self.assertEqual(self.kit.weight_g, 500 + 2 * 50)
        self.assertEqual(self.kit.components, (("A", 1), ("B", 2)))
        self.assertTrue(self.kit.taxable)
        self.assertIs(self.cat.get("KIT"), self.kit)
        self.assertEqual(self.cat.get("A").components, ())

    def test_stock_is_limited_by_the_scarcest_component(self) -> None:
        self.assertEqual(self.cat.stock("KIT"), 10)
        self.cat.reserve("A", 7)
        self.assertEqual(self.cat.stock("KIT"), 3)
        self.cat.reserve("B", 90)
        self.assertEqual(self.cat.stock("KIT"), 3)
        self.cat.reserve("B", 4)
        self.assertEqual(self.cat.stock("KIT"), 3)
        self.cat.reserve("B", 1)
        self.assertEqual(self.cat.stock("KIT"), 2)

    def test_ordering_a_bundle(self) -> None:
        order = self.svc.place_order("c1", [("KIT", 3)])
        self.assertEqual((self.cat.stock("A"), self.cat.stock("B")), (7, 94))
        line = order.lines[0]
        self.assertEqual((line.sku, line.qty, line.unit_cents, line.line_cents), ("KIT", 3, 2000, 6000))
        self.assertEqual((order.subtotal, order.tax), (6000, 480))
        self.assertEqual(order.shipping, shipping_cost(3 * 600, "domestic"))
        receipt = self.svc.receipt(order.id)
        self.assertIn("  KIT x3 @ $20.00 = $60.00", receipt)
        self.assertNotIn("A x", receipt)

    def test_out_of_stock_is_all_or_nothing(self) -> None:
        self.cat.reserve("A", 8)
        with self.assertRaises(ValueError) as ctx:
            self.svc.place_order("c1", [("KIT", 3)])
        self.assertEqual(str(ctx.exception), "out of stock")
        self.assertEqual((self.cat.stock("A"), self.cat.stock("B")), (2, 100))
        with self.assertRaises(ValueError):
            self.cat.reserve("KIT", 3)
        self.assertEqual((self.cat.stock("A"), self.cat.stock("B")), (2, 100))
        self.cat.reserve("KIT", 2)
        self.assertEqual((self.cat.stock("A"), self.cat.stock("B")), (0, 96))

    def test_cancel_releases_the_components(self) -> None:
        order = self.svc.place_order("c1", [("KIT", 4), ("D", 2)])
        self.svc.cancel_order(order.id)
        self.assertEqual([self.cat.stock(s) for s in "ABD"], [10, 100, 50])
        self.assertEqual(self.cat.stock("KIT"), 10)

    def test_validation_errors_register_nothing(self) -> None:
        cases = [
            (("KIT", "x", {"A": 1}, 1), "duplicate product"),
            (("X", "x", {}, 1), "empty bundle"),
            (("X", "x", {"Q": 1}, 1), "unknown product"),
            (("X", "x", {"KIT": 1}, 1), "nested bundle"),
            (("X", "x", {"A": 0}, 1), "quantity must be a positive integer"),
            (("X", "x", {"A": 1, "B": True}, 1), "quantity must be a positive integer"),
        ]
        for args, message in cases:
            with self.assertRaises(ValueError) as ctx:
                self.cat.add_bundle(*args)
            self.assertEqual(str(ctx.exception), message, args)
        with self.assertRaises(ValueError) as ctx:
            self.cat.get("X")
        self.assertEqual(str(ctx.exception), "unknown product")

    def test_component_totals_report(self) -> None:
        from src import reports

        self.svc.place_order("c1", [("KIT", 2), ("A", 1)])
        self.svc.place_order("c2", [("D", 4)])
        gone = self.svc.place_order("c3", [("KIT", 1)])
        self.svc.cancel_order(gone.id)
        orders = list(self.svc.orders.values())
        self.assertEqual(reports.component_totals(orders, self.cat), {"A": 3, "B": 4, "D": 4})
        self.assertEqual(reports.component_totals([], self.cat), {})
