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

from src.pricing import line_tax


def exact_line_value(order, line) -> Fraction:
    paid_goods = order.subtotal - order.discount
    value = Fraction(line.line_cents * paid_goods, order.subtotal)
    if line.taxable:
        value += line_tax(line.line_cents)
    return value


def line_of(order, sku):
    return next(line for line in order.lines if line.sku == sku)


class RefundFairness(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = make()
        self.order = self.svc.place_order("c1", [("A", 4), ("B", 10)], "SAVE10", "domestic")
        self.refundable = self.order.total - self.order.shipping

    def test_everything_in_one_call_refunds_goods_and_tax_exactly(self) -> None:
        amount = self.svc.refund(self.order.id, {"A": 4, "B": 10})
        self.assertEqual(amount, self.refundable)
        self.assertEqual(self.order.refunded, self.refundable)
        self.assertEqual(self.order.status, "refunded")

    def test_one_unit_at_a_time_adds_up_exactly(self) -> None:
        total = 0
        calls = [("A", 1)] * 4 + [("B", 1)] * 10
        for index, (sku, qty) in enumerate(calls):
            amount = self.svc.refund(self.order.id, {sku: qty})
            exact = exact_line_value(self.order, line_of(self.order, sku)) / line_of(self.order, sku).qty
            tolerance = 2 if index == len(calls) - 1 else 1
            self.assertLessEqual(abs(amount - exact), tolerance, (index, amount, float(exact)))
            self.assertGreaterEqual(amount, 0)
            total += amount
        self.assertEqual(total, self.refundable)
        self.assertEqual(self.order.refunded, self.refundable)
        self.assertEqual(self.order.status, "refunded")
        self.assertEqual([self.svc.catalog.stock(s) for s in "AB"], [10, 100])

    def test_partial_refund_is_proportional_to_what_was_paid(self) -> None:
        amount = self.svc.refund(self.order.id, {"A": 3})
        exact = exact_line_value(self.order, line_of(self.order, "A")) * 3 / 4
        self.assertLessEqual(abs(amount - exact), 1)
        self.assertEqual(self.order.status, "partially_refunded")

    def test_shipping_is_never_refunded(self) -> None:
        self.assertGreater(self.order.shipping, 0)
        self.svc.refund(self.order.id, {"A": 4})
        self.svc.refund(self.order.id, {"B": 10})
        self.assertEqual(self.order.refunded, self.refundable)

    def test_cannot_return_more_than_bought(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self.svc.refund(self.order.id, {"A": 5})
        self.assertEqual(str(ctx.exception), "cannot refund more than purchased")
        self.assertEqual((self.order.refunded, self.order.status), (0, "placed"))
        self.assertEqual(self.svc.catalog.stock("A"), 6)
        self.svc.refund(self.order.id, {"A": 3})
        with self.assertRaises(ValueError) as ctx:
            self.svc.refund(self.order.id, {"A": 2})
        self.assertEqual(str(ctx.exception), "cannot refund more than purchased")
        self.assertEqual(self.svc.catalog.stock("A"), 9)

    def test_failed_call_changes_nothing_even_if_first_item_was_valid(self) -> None:
        stock = [self.svc.catalog.stock(s) for s in "AB"]
        with self.assertRaises(ValueError):
            self.svc.refund(self.order.id, {"A": 1, "B": 11})
        self.assertEqual([self.svc.catalog.stock(s) for s in "AB"], stock)
        self.assertEqual(self.order.refunded, 0)

    def test_unknown_sku_and_finished_orders(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self.svc.refund(self.order.id, {"Z": 1})
        self.assertEqual(str(ctx.exception), "not in order")
        self.svc.refund(self.order.id, {"A": 4, "B": 10})
        with self.assertRaises(ValueError) as ctx:
            self.svc.refund(self.order.id, {"A": 1})
        self.assertEqual(str(ctx.exception), "cannot refund")

    def test_untaxed_goods_and_gold_discount(self) -> None:
        svc = make()
        order = svc.place_order("c2", [("D", 3), ("B", 7)], None, "domestic")
        refundable = order.total - order.shipping
        paid = 0
        for sku, qty in [("D", 1), ("B", 3), ("D", 2), ("B", 4)]:
            paid += svc.refund(order.id, {sku: qty})
        self.assertEqual(paid, refundable)
        self.assertEqual(order.status, "refunded")
