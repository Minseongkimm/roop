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

import time
from collections import defaultdict

from src import reports
from src.models import Order


def big_orders(count: int = 30000, customers: int = 4000) -> list[Order]:
    orders = []
    for index in range(count):
        orders.append(
            Order(
                id=index + 1,
                cust_id=f"cust-{(index * 7919) % customers:05d}",
                day=f"2026-02-{index % 28 + 1:02d}",
                lines=[],
                subtotal=0,
                discount=0,
                tax=0,
                shipping=0,
                total=(index * 37) % 5000 + 1,
                status="cancelled" if index % 17 == 0 else "placed",
            )
        )
    return orders


def brute_top(orders, n):
    totals = defaultdict(int)
    for order in orders:
        if order.status != "cancelled":
            totals[order.cust_id] += order.total
    ranked = sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))
    return ranked[:n]


class TopCustomers(unittest.TestCase):
    def test_same_answers_as_a_simple_reference(self) -> None:
        orders = big_orders(600, 40)
        for n in (0, 1, 3, 10, 40, 100):
            self.assertEqual(reports.top_customers(orders, n), brute_top(orders, n), n)

    def test_ties_break_by_customer_id_and_cancelled_orders_do_not_count(self) -> None:
        def order(index, customer, total, status="placed"):
            return Order(index, customer, "2026-01-01", [], 0, 0, 0, 0, total, status)

        orders = [
            order(1, "zed", 500),
            order(2, "amy", 500),
            order(3, "bob", 900, "cancelled"),
            order(4, "cat", 700),
            order(5, "amy", 0),
            order(6, "dan", 0),
        ]
        self.assertEqual(
            reports.top_customers(orders, 5),
            [("cat", 700), ("amy", 500), ("zed", 500), ("dan", 0)],
        )
        self.assertEqual(reports.top_customers(orders, 2), [("cat", 700), ("amy", 500)])
        self.assertEqual(reports.top_customers([], 3), [])

    def test_is_fast_on_large_inputs(self) -> None:
        orders = big_orders()
        started = time.perf_counter()
        top = reports.top_customers(orders, 5)
        elapsed = time.perf_counter() - started
        self.assertEqual(top, brute_top(orders, 5))
        self.assertLess(elapsed, 1.0, f"top_customers took {elapsed:.2f}s on 30000 orders")

    def test_other_reports_stay_fast_and_correct(self) -> None:
        orders = big_orders()
        started = time.perf_counter()
        daily = reports.daily_totals(orders)
        by_customer = reports.customer_totals(orders)
        text = reports.render_report(orders)
        self.assertLess(time.perf_counter() - started, 1.0)
        self.assertEqual(len(daily), 28)
        self.assertEqual(len(by_customer), 4000)
        self.assertTrue(text.startswith("Orders: "))
