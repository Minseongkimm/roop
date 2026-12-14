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


class LoyaltyPoints(unittest.TestCase):
    def test_points_follow_goods_actually_paid(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 2), ("B", 3)], "SAVE10")
        self.assertEqual((order.subtotal, order.discount), (4748, 475))
        self.assertEqual(order.points_earned, 42)
        self.assertEqual(svc.customers.points("c1"), 42)

    def test_tax_and_shipping_do_not_earn_points(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("B", 40)], None, "intl")
        self.assertGreater(order.tax + order.shipping, 0)
        self.assertEqual(order.points_earned, (order.subtotal - order.discount) // 100)

    def test_tier_multipliers(self) -> None:
        svc = make()
        gold = svc.place_order("c2", [("C", 1)])
        silver = svc.place_order("c3", [("B", 10)])
        self.assertEqual(gold.points_earned, (4999 - gold.discount) * 200 // 10000)
        self.assertEqual(gold.points_earned, 89)
        self.assertEqual(silver.points_earned, (2500 - silver.discount) * 150 // 10000)
        self.assertEqual(silver.points_earned, 35)
        self.assertEqual(svc.customers.points("c2"), 89)
        self.assertEqual(svc.customers.points("c3"), 35)

    def test_flat_coupon_reduces_points(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 1), ("B", 4)], "FIVE")
        self.assertEqual(order.points_earned, (2999 - 500) // 100)

    def test_cancelling_takes_the_points_back(self) -> None:
        svc = make()
        svc.customers.add_points("c1", 10)
        first = svc.place_order("c1", [("A", 2)])
        second = svc.place_order("c1", [("B", 20)])
        total = svc.customers.points("c1")
        self.assertEqual(total, 10 + first.points_earned + second.points_earned)
        svc.cancel_order(first.id)
        self.assertEqual(svc.customers.points("c1"), 10 + second.points_earned)
        svc.cancel_order(second.id)
        self.assertEqual(svc.customers.points("c1"), 10)

    def test_balance_never_goes_below_zero(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 2)])
        svc.customers.add_points("c1", -(svc.customers.points("c1") - 5))
        self.assertEqual(svc.customers.points("c1"), 5)
        svc.cancel_order(order.id)
        self.assertEqual(svc.customers.points("c1"), 0)

    def test_other_customers_unaffected_and_cancel_twice_still_fails(self) -> None:
        svc = make()
        a = svc.place_order("c1", [("A", 2)])
        svc.place_order("c2", [("A", 1)])
        before = svc.customers.points("c2")
        svc.cancel_order(a.id)
        self.assertEqual(svc.customers.points("c2"), before)
        with self.assertRaises(ValueError):
            svc.cancel_order(a.id)
        self.assertEqual(svc.customers.points("c1"), 0)
