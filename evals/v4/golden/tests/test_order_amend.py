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

import copy


def snapshot(svc: OrderService):
    return (
        [svc.catalog.stock(s) for s in "ABCD"],
        [svc.customers.points(c) for c in ("c1", "c2", "c3")],
        copy.deepcopy(svc.orders),
    )


def figures(order):
    return (order.subtotal, order.discount, order.tax, order.shipping, order.total, order.points_earned)


class Amend(unittest.TestCase):
    def fresh(self, who, items, coupon, zone, day, tier=None):
        other = make()
        if tier:
            other.customers.get(who).tier = tier
        return other.place_order(who, items, coupon, zone, day)

    def test_amended_order_prices_like_a_fresh_one(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 2), ("B", 3)], "SAVE10", "intl", "2026-01-09")
        first_total = order.total
        same = svc.amend_order(order.id, [("A", 5), ("C", 1)])
        self.assertIs(same, order)
        fresh = self.fresh("c1", [("A", 5), ("C", 1)], "SAVE10", "intl", "2026-01-09")
        self.assertEqual(figures(order), figures(fresh))
        self.assertEqual([(l.sku, l.qty, l.line_cents) for l in order.lines], [(l.sku, l.qty, l.line_cents) for l in fresh.lines])
        self.assertEqual(order.id, 1)
        self.assertEqual(len(svc.orders), 1)
        self.assertEqual((order.revision, order.status, order.day), (1, "placed", "2026-01-09"))
        self.assertEqual(order.history, [(0, first_total), (1, order.total)])

    def test_stock_and_points_follow_the_amendment(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 8), ("B", 3)])
        self.assertEqual((svc.catalog.stock("A"), svc.catalog.stock("B")), (2, 97))
        svc.amend_order(order.id, [("A", 10), ("D", 4)])
        self.assertEqual([svc.catalog.stock(s) for s in "ABCD"], [0, 100, 5, 46])
        self.assertEqual(svc.customers.points("c1"), order.points_earned)
        svc.amend_order(order.id, [("B", 1)])
        self.assertEqual([svc.catalog.stock(s) for s in "ABCD"], [10, 99, 5, 50])
        self.assertEqual(svc.customers.points("c1"), order.points_earned)
        self.assertEqual(order.revision, 2)
        self.assertEqual(len(order.history), 3)

    def test_failed_amendments_change_nothing(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 8), ("B", 3)], "FIVE")
        svc.place_order("c2", [("C", 2)])
        before = snapshot(svc)
        cases = [
            ([("A", 11)], "out of stock"),
            ([("A", 1), ("C", 4)], "out of stock"),
            ([("B", 5), ("Z", 1)], "unknown product"),
            ([("B", 2), ("A", 0)], "quantity must be a positive integer"),
            ([], "empty order"),
        ]
        for items, message in cases:
            with self.assertRaises(ValueError) as ctx:
                svc.amend_order(order.id, items)
            self.assertEqual(str(ctx.exception), message, items)
            self.assertEqual(snapshot(svc), before, items)

    def test_only_placed_orders_can_be_amended(self) -> None:
        svc = make()
        cancelled = svc.place_order("c1", [("A", 1)])
        svc.cancel_order(cancelled.id)
        refunded = svc.place_order("c1", [("B", 2)])
        svc.refund(refunded.id, {"B": 1})
        before = snapshot(svc)
        for order_id in (cancelled.id, refunded.id):
            with self.assertRaises(ValueError) as ctx:
                svc.amend_order(order_id, [("B", 1)])
            self.assertEqual(str(ctx.exception), "cannot amend")
        with self.assertRaises(ValueError) as ctx:
            svc.amend_order(99, [("B", 1)])
        self.assertEqual(str(ctx.exception), "unknown order")
        self.assertEqual(snapshot(svc), before)

    def test_current_tier_applies_and_same_items_keep_the_price(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 3)], "SAVE10", "domestic", "2026-02-01")
        svc.customers.get("c1").tier = "gold"
        svc.amend_order(order.id, [("A", 3)])
        fresh = self.fresh("c1", [("A", 3)], "SAVE10", "domestic", "2026-02-01", tier="gold")
        self.assertEqual(figures(order), figures(fresh))
        self.assertEqual(order.revision, 1)
        self.assertEqual(svc.catalog.stock("A"), 7)

    def test_duplicate_skus_and_free_shipping_boundary(self) -> None:
        svc = make()
        order = svc.place_order("c3", [("B", 1)])
        svc.amend_order(order.id, [("A", 2), ("A", 3), ("C", 1)])
        fresh = self.fresh("c3", [("A", 2), ("A", 3), ("C", 1)], None, "domestic", "2026-01-01")
        self.assertEqual(figures(order), figures(fresh))
        self.assertEqual(len(order.lines), 3)
        self.assertEqual(svc.catalog.stock("A"), 5)
        self.assertEqual(order.shipping, 0)

    def test_receipt_and_cancel_after_amend(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 2)])
        svc.amend_order(order.id, [("B", 4)])
        self.assertIn("  B x4 @ $2.50 = $10.00", svc.receipt(order.id))
        self.assertNotIn("A x", svc.receipt(order.id))
        svc.cancel_order(order.id)
        self.assertEqual([svc.catalog.stock(s) for s in "AB"], [10, 100])
