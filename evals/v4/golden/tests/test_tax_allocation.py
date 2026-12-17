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

import random


def rhu(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


class Allocate(unittest.TestCase):
    def test_examples(self) -> None:
        from src.pricing import allocate

        self.assertEqual(allocate(100, [1, 1, 1]), [34, 33, 33])
        self.assertEqual(allocate(10, [1, 1]), [5, 5])
        self.assertEqual(allocate(1, [1, 1, 1]), [1, 0, 0])
        self.assertEqual(allocate(2, [1, 1, 1]), [1, 1, 0])
        self.assertEqual(allocate(0, [3, 4]), [0, 0])
        self.assertEqual(allocate(5, [0, 3, 0]), [0, 5, 0])
        self.assertEqual(allocate(7, [2, 3, 5]), [1, 2, 4])
        self.assertEqual(allocate(475, [3998, 750]), [400, 75])
        self.assertEqual(allocate(0, []), [])
        with self.assertRaises(ValueError) as ctx:
            allocate(5, [0, 0])
        self.assertEqual(str(ctx.exception), "no weights")

    def test_properties(self) -> None:
        from src.pricing import allocate

        rng = random.Random(7)
        for _ in range(300):
            weights = [rng.randint(0, 900) for _ in range(rng.randint(1, 6))]
            if sum(weights) == 0:
                continue
            total = rng.randint(0, 5000)
            parts = allocate(total, weights)
            self.assertEqual(sum(parts), total)
            for part, weight in zip(parts, weights):
                exact = Fraction(total * weight, sum(weights))
                self.assertLess(abs(part - exact), 1)


class TaxPerLine(unittest.TestCase):
    def test_discount_is_spread_before_tax(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 2), ("B", 3)], "SAVE10")
        self.assertEqual([line.discount_cents for line in order.lines], [400, 75])
        self.assertEqual([line.tax_cents for line in order.lines], [288, 54])
        self.assertEqual((order.subtotal, order.discount, order.tax), (4748, 475, 342))
        self.assertEqual(order.total, 4748 - 475 + 342 + order.shipping)

    def test_untaxed_lines_and_no_discount(self) -> None:
        svc = make()
        order = svc.place_order("c3", [("D", 4), ("A", 3)], None)
        discount = order.discount
        self.assertEqual(sum(line.discount_cents for line in order.lines), discount)
        d_line, a_line = order.lines
        self.assertEqual(d_line.tax_cents, 0)
        self.assertEqual(a_line.tax_cents, rhu((a_line.line_cents - a_line.discount_cents) * 800, 10000))
        self.assertEqual(order.tax, a_line.tax_cents)

    def test_gold_with_coupon_over_three_lines(self) -> None:
        svc = make()
        order = svc.place_order("c2", [("A", 1), ("B", 1), ("D", 1)], "SAVE10")
        weights = [line.line_cents for line in order.lines]
        self.assertEqual(sum(line.discount_cents for line in order.lines), order.discount)
        shares = []
        floors = [order.discount * w // sum(weights) for w in weights]
        left = order.discount - sum(floors)
        ranks = sorted(range(3), key=lambda i: (-(order.discount * weights[i] % sum(weights)), i))
        shares = list(floors)
        for index in ranks[:left]:
            shares[index] += 1
        self.assertEqual([line.discount_cents for line in order.lines], shares)
        expected_tax = sum(
            rhu((line.line_cents - line.discount_cents) * 800, 10000) for line in order.lines if line.taxable
        )
        self.assertEqual(order.tax, expected_tax)
        self.assertEqual(order.total, order.subtotal - order.discount + order.tax + order.shipping)


class Refunds(unittest.TestCase):
    def paid(self, line) -> int:
        return line.line_cents - line.discount_cents + line.tax_cents

    def cumulative(self, line, returned: int) -> int:
        paid = self.paid(line)
        return paid if returned == line.qty else paid * returned // line.qty

    def test_one_unit_at_a_time(self) -> None:
        svc = make()
        order = svc.place_order("c2", [("A", 3), ("B", 5)], "FIVE")
        seen = {"A": 0, "B": 0}
        total = 0
        for sku in ["A", "B", "A", "B", "B", "A", "B", "B"]:
            line = next(item for item in order.lines if item.sku == sku)
            expected = self.cumulative(line, seen[sku] + 1) - self.cumulative(line, seen[sku])
            amount = svc.refund(order.id, {sku: 1})
            self.assertEqual(amount, expected, (sku, seen))
            seen[sku] += 1
            total += amount
        self.assertEqual(total, order.total - order.shipping)
        self.assertEqual((order.refunded, order.status), (order.total - order.shipping, "refunded"))

    def test_multi_line_call_and_partial_status(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 4), ("D", 6)], "SAVE10")
        a_line, d_line = order.lines
        amount = svc.refund(order.id, {"A": 3, "D": 2})
        expected = self.cumulative(a_line, 3) + self.cumulative(d_line, 2)
        self.assertEqual(amount, expected)
        self.assertEqual(order.status, "partially_refunded")
        rest = svc.refund(order.id, {"A": 1, "D": 4})
        self.assertEqual(amount + rest, order.total - order.shipping)
        self.assertEqual(order.status, "refunded")

    def test_over_return_changes_nothing(self) -> None:
        svc = make()
        order = svc.place_order("c1", [("A", 2), ("B", 2)])
        svc.refund(order.id, {"A": 1})
        stock = [svc.catalog.stock(s) for s in "AB"]
        refunded = order.refunded
        with self.assertRaises(ValueError) as ctx:
            svc.refund(order.id, {"B": 1, "A": 2})
        self.assertEqual(str(ctx.exception), "cannot refund more than purchased")
        self.assertEqual([svc.catalog.stock(s) for s in "AB"], stock)
        self.assertEqual(order.refunded, refunded)
        self.assertEqual(order.returned, {"A": 1})


class TaxByDay(unittest.TestCase):
    def test_report(self) -> None:
        from src import reports

        svc = make()
        a = svc.place_order("c1", [("A", 2), ("B", 3)], "SAVE10", "domestic", "2026-03-02")
        b = svc.place_order("c2", [("C", 1)], None, "domestic", "2026-03-01")
        c = svc.place_order("c3", [("B", 2)], None, "domestic", "2026-03-02")
        gone = svc.place_order("c1", [("A", 1)], None, "domestic", "2026-03-05")
        svc.cancel_order(gone.id)
        orders = list(svc.orders.values())
        self.assertEqual(
            reports.tax_by_day(orders),
            {"2026-03-01": b.tax, "2026-03-02": a.tax + c.tax},
        )
        self.assertEqual(list(reports.tax_by_day(orders)), ["2026-03-01", "2026-03-02"])
        self.assertEqual(reports.tax_by_day([]), {})
