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


PRICES = {"A": (1999, 500, True), "B": (250, 50, True), "C": (4999, 2000, True), "D": (333, 20, False)}
RATES = {"EUR": (9, 10), "KRW": (13, 1)}
TIER_BPS = {"basic": 0, "silver": 500, "gold": 1000}
ZONES = {"domestic": (500, 100), "intl": (1500, 400)}


def rhu(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


def expected(tier, items, coupon, zone, currency):
    num, den = RATES.get(currency, (1, 1))
    lines = []
    weight = 0
    usd = 0
    for sku, qty in items:
        price, grams, taxable = PRICES[sku]
        unit = rhu(price * num, den)
        lines.append((unit * qty, taxable))
        weight += grams * qty
        usd += price * qty
    subtotal = sum(line for line, _ in lines)
    discount = rhu(subtotal * TIER_BPS[tier], 10000)
    rest = subtotal - discount
    if coupon == "SAVE10":
        discount += rhu(rest * 1000, 10000)
    elif coupon == "FIVE":
        discount += min(rhu(500 * num, den), rest)
    tax = sum(rhu(line * 800, 10000) for line, taxable in lines if taxable)
    goods = subtotal - discount
    base, step = ZONES[zone]
    cost = base + step * max(0, -(-weight // 500) - 1)
    cost += rhu(cost * 7, 100)
    shipping = 0 if goods >= rhu(10000 * num, den) else rhu(cost * num, den)
    return (subtotal, discount, tax, shipping, goods + tax + shipping, usd // 100)


def make_rates() -> OrderService:
    svc = make()
    return OrderService(svc.catalog, svc.customers, rates=dict(RATES))


class CurrencyHelpers(unittest.TestCase):
    def test_convert(self) -> None:
        from src.currency import convert

        self.assertEqual(convert(1999, (9, 10)), 1799)
        self.assertEqual(convert(535, (9, 10)), 482)
        self.assertEqual(convert(5, (1, 2)), 3)
        self.assertEqual(convert(0, (13, 1)), 0)
        self.assertEqual(convert(7, (1, 1)), 7)
        self.assertEqual(convert(250, (13, 1)), 3250)

    def test_format_money(self) -> None:
        from src.currency import format_money

        self.assertEqual(format_money(5, "USD"), "$0.05")
        self.assertEqual(format_money(123456, "EUR"), "\u20ac1234.56")
        self.assertEqual(format_money(1500, "KRW"), "\u20a91500")
        self.assertEqual(format_money(-12, "KRW"), "-\u20a912")
        self.assertEqual(format_money(-5, "EUR"), "-\u20ac0.05")
        self.assertEqual(format_money(0, "KRW"), "\u20a90")
        with self.assertRaises(ValueError) as ctx:
            format_money(1, "GBP")
        self.assertEqual(str(ctx.exception), "unknown currency")


class CurrencyOrders(unittest.TestCase):
    def test_literal_examples_and_receipts(self) -> None:
        svc = make_rates()
        krw = svc.place_order("c1", [("B", 1)], None, "domestic", "2026-01-01", currency="KRW")
        self.assertEqual((krw.subtotal, krw.discount, krw.tax, krw.shipping, krw.total), (3250, 0, 260, 6955, 10465))
        self.assertEqual(krw.currency, "KRW")
        self.assertEqual(
            svc.receipt(krw.id),
            "Order #1 (2026-01-01) placed\n  B x1 @ \u20a93250 = \u20a93250\nSubtotal: \u20a93250\n"
            "Discount: -\u20a90\nTax: \u20a9260\nShipping: \u20a96955\nTotal: \u20a910465",
        )
        eur = svc.place_order("c1", [("A", 1)], None, "domestic", "2026-01-01", currency="EUR")
        self.assertEqual((eur.subtotal, eur.tax, eur.shipping, eur.total), (1799, 144, 482, 2425))
        self.assertEqual(
            svc.receipt(eur.id),
            "Order #2 (2026-01-01) placed\n  A x1 @ \u20ac17.99 = \u20ac17.99\nSubtotal: \u20ac17.99\n"
            "Discount: -\u20ac0.00\nTax: \u20ac1.44\nShipping: \u20ac4.82\nTotal: \u20ac24.25",
        )

    def test_many_combinations_match_the_rules(self) -> None:
        cases = [
            ("c1", [("A", 2), ("B", 3)], "SAVE10", "domestic", "EUR"),
            ("c2", [("C", 1), ("D", 4)], "FIVE", "intl", "KRW"),
            ("c3", [("B", 10), ("D", 3)], None, "domestic", "EUR"),
            ("c2", [("C", 3)], None, "intl", "KRW"),
            ("c1", [("D", 7), ("A", 1), ("B", 9)], "FIVE", "intl", "EUR"),
            ("c3", [("A", 4)], "SAVE10", "domestic", "USD"),
        ]
        tiers = {"c1": "basic", "c2": "gold", "c3": "silver"}
        for who, items, coupon, zone, currency in cases:
            svc = make_rates()
            order = svc.place_order(who, items, coupon, zone, "2026-01-05", currency=currency)
            got = (order.subtotal, order.discount, order.tax, order.shipping, order.total, order.points_earned)
            self.assertEqual(got, expected(tiers[who], items, coupon, zone, currency), (who, items, currency))
            self.assertEqual(order.currency, currency)

    def test_usd_default_is_unchanged_and_unknown_currency_is_rejected_early(self) -> None:
        svc = make_rates()
        order = svc.place_order("c1", [("A", 1)])
        self.assertEqual(order.currency, "USD")
        stock = [svc.catalog.stock(s) for s in "ABCD"]
        with self.assertRaises(ValueError) as ctx:
            svc.place_order("c1", [("A", 1), ("B", 2)], currency="GBP")
        self.assertEqual(str(ctx.exception), "unknown currency")
        self.assertEqual([svc.catalog.stock(s) for s in "ABCD"], stock)
        plain = make()
        with self.assertRaises(ValueError):
            plain.place_order("c1", [("A", 1)], currency="EUR")
        self.assertEqual(plain.place_order("c1", [("A", 1)], currency="USD").currency, "USD")

    def test_refund_keeps_working_in_the_order_currency(self) -> None:
        svc = make_rates()
        order = svc.place_order("c1", [("A", 2), ("B", 3)], "SAVE10", "domestic", "2026-01-05", currency="EUR")
        line = order.lines[0]
        share = line.line_cents * 1 // line.qty
        expected_amount = share + order.tax * share // order.subtotal
        self.assertEqual(svc.refund(order.id, {"A": 1}), expected_amount)


class CurrencyReports(unittest.TestCase):
    def build(self):
        svc = make_rates()
        svc.place_order("c1", [("A", 1)], None, "domestic", "2026-01-01", currency="EUR")
        svc.place_order("c2", [("B", 2)], None, "domestic", "2026-01-01", currency="KRW")
        svc.place_order("c3", [("B", 4)], None, "domestic", "2026-01-02", currency="USD")
        svc.place_order("c1", [("D", 3)], None, "domestic", "2026-01-02", currency="EUR")
        svc.place_order("c1", [("A", 2)], None, "domestic", "2026-01-02", currency="USD")
        gone = svc.place_order("c2", [("C", 1)], None, "domestic", "2026-01-03", currency="KRW")
        svc.cancel_order(gone.id)
        return svc, list(svc.orders.values())

    def test_revenue_by_currency(self) -> None:
        from src import reports

        svc, orders = self.build()
        got = reports.revenue_by_currency(orders)
        self.assertEqual(list(got), ["EUR", "KRW", "USD"])
        self.assertEqual(got["EUR"], orders[0].total + orders[3].total)
        self.assertEqual(got["KRW"], orders[1].total)
        self.assertEqual(got["USD"], orders[2].total + orders[4].total)
        self.assertEqual(reports.revenue_by_currency([]), {})

    def test_daily_totals_and_report_filter_by_currency(self) -> None:
        from src import reports

        svc, orders = self.build()
        self.assertEqual(
            reports.daily_totals(orders),
            {"2026-01-02": orders[2].total + orders[4].total},
        )
        self.assertEqual(
            reports.daily_totals(orders, "EUR"),
            {"2026-01-01": orders[0].total, "2026-01-02": orders[3].total},
        )
        text = reports.render_report(orders, "KRW")
        self.assertEqual(
            text,
            f"Orders: 1\nRevenue: \u20a9{orders[1].total}\nAverage: \u20a9{orders[1].total}\n  2026-01-01: \u20a9{orders[1].total}",
        )
        usd = reports.render_report(orders)
        self.assertTrue(usd.startswith("Orders: 2\nRevenue: $"))
