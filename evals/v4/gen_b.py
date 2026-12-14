"""v4 tasks 7-11: receipt module, refund and loyalty bugs, performance, backorders."""

from __future__ import annotations

from gen_lib import PREAMBLE, add_task, baseline_block, cut_def, fix, sub
from gen_a import AST_HELPERS


def _extract_receipt() -> None:
    receipt = '''"""Receipt rendering."""

from __future__ import annotations

from src.models import Order
from src.reports import fmt_money


def render_receipt(order: Order) -> str:
    rows: list[str] = [f"Order #{order.id} ({order.day}) {order.status}"]
    for line in order.lines:
        rows.append(f"  {line.sku} x{line.qty} @ {fmt_money(line.unit_cents)} = {fmt_money(line.line_cents)}")
    rows.append(f"Subtotal: {fmt_money(order.subtotal)}")
    rows.append(f"Discount: -{fmt_money(order.discount)}")
    rows.append(f"Tax: {fmt_money(order.tax)}")
    rows.append(f"Shipping: {fmt_money(order.shipping)}")
    rows.append(f"Total: {fmt_money(order.total)}")
    return "\\n".join(rows)
'''
    orders = cut_def(fix("orders.py"), "_money")
    start = orders.index("    def receipt(")
    end = orders.index("    def _get(")
    orders = orders[:start] + "    def receipt(self, order_id: int) -> str:\n        return render_receipt(self._get(order_id))\n\n" + orders[end:]
    orders = sub(orders, "from src.pricing import", "from src.receipt import render_receipt\nfrom src.pricing import")
    tests = PREAMBLE + AST_HELPERS + baseline_block() + '''

class ReceiptModule(unittest.TestCase):
    def test_render_receipt_matches_service(self) -> None:
        from src.receipt import render_receipt

        svc = make()
        order = svc.place_order("c2", [("A", 2), ("D", 3)], "SAVE10", "intl")
        self.assertEqual(render_receipt(order), svc.receipt(order.id))
        self.assertTrue(render_receipt(order).startswith("Order #1 (2026-01-01) placed\\n  A x2 @ $19.99 = $39.98"))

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
'''
    add_task(
        task_id="extract-receipt-module",
        difficulty="hard",
        category="refactor",
        title="Move receipt rendering out of OrderService",
        description=(
            "Refactor with no behavior change. Move the receipt text rendering out of OrderService into a "
            "new module src/receipt.py exposing render_receipt(order) -> str. OrderService.receipt(order_id) "
            "must keep working by delegating to it. orders.py must no longer contain any receipt formatting "
            "(no 'Subtotal:', 'Total:' etc.) and must no longer define its own money formatter: receipt.py "
            "must reuse the existing formatter from reports.py instead of copying it, and importing "
            "src.receipt on its own must not create an import cycle with src.orders. Receipt text must stay byte-identical."
        ),
        acceptance="receipt rendering lives in src/receipt.py, no duplicate formatter, no import cycle",
        src_files=["src/receipt.py", "src/orders.py", "src/reports.py"],
        tests=tests,
        reference={"src/receipt.py": receipt, "src/orders.py": orders},
    )


REFUND_TESTS = PREAMBLE + '''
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
'''


def _refund_bug() -> None:
    orders = fix("orders.py")
    start = orders.index("    def refund(")
    end = orders.index("    def receipt(")
    block = '''    def refund(self, order_id: int, returns: dict[str, int]) -> int:
        order: Order = self._get(order_id)
        if order.status not in ("placed", "partially_refunded"):
            raise ValueError("cannot refund")
        paid_goods: int = order.subtotal - order.discount
        by_sku: dict[str, OrderLine] = {}
        amount: int = 0
        for sku, qty in returns.items():
            if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                raise ValueError("quantity must be a positive integer")
            matching: list[OrderLine] = [line for line in order.lines if line.sku == sku]
            if not matching:
                raise ValueError("not in order")
            line: OrderLine = matching[0]
            before: int = order.returned.get(sku, 0)
            if before + qty > line.qty:
                raise ValueError("cannot refund more than purchased")
            by_sku[sku] = line
            numerator: int = line.line_cents * paid_goods
            if line.taxable:
                numerator += line_tax(line.line_cents) * order.subtotal
            denominator: int = line.qty * order.subtotal
            amount += round_half_up((before + qty) * numerator, denominator) - round_half_up(
                before * numerator, denominator
            )
        for sku, qty in returns.items():
            self.catalog.release(sku, qty)
            order.returned[sku] = order.returned.get(sku, 0) + qty
        if all(order.returned.get(line.sku, 0) >= line.qty for line in order.lines):
            amount = order.total - order.shipping - order.refunded
            order.status = "refunded"
        else:
            order.status = "partially_refunded"
        order.refunded += amount
        return amount

'''
    orders = orders[:start] + block + orders[end:]
    orders = sub(orders, "from src.pricing import", "from src.money import round_half_up\nfrom src.pricing import")
    money = '''def round_half_up(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)
'''
    add_task(
        task_id="bug-refund-rounding",
        difficulty="hard",
        category="bug",
        title="Partial refunds are off by cents and do not add up",
        description=(
            "Bug report: support says partial refunds are a few cents off, customers can get back more than "
            "they paid, and returning everything piece by piece never adds up to what was paid. Find and fix "
            "the cause in OrderService.refund. Rules: a refund is proportional to what the customer actually "
            "paid for the returned units (the order discount applies to goods pro rata to line amounts, tax "
            "is included, shipping is never refunded), within one cent per call; returning everything, in one "
            "call or in many, refunds exactly the order total minus shipping and then marks the order "
            "'refunded'; returning more units of a product than were bought raises "
            "ValueError('cannot refund more than purchased') and changes nothing (no stock, no counters). "
            "Keep the other error messages and the statuses 'placed' and 'partially_refunded' as they are."
        ),
        acceptance="refunds are fair, exact in total, and bounded by what was bought",
        src_files=["src/orders.py"],
        tests=REFUND_TESTS,
        reference={"src/orders.py": _inline_half_up(orders)},
    )


def _inline_half_up(orders: str) -> str:
    """Reference keeps everything inside orders.py (the task lists only that file)."""
    orders = sub(orders, "from src.money import round_half_up\n", "")
    helper = '''def _half_up(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


'''
    orders = sub(orders, "class OrderService:", helper + "class OrderService:")
    return orders.replace("round_half_up(", "_half_up(")


LOYALTY_TESTS = PREAMBLE + '''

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
'''


def _loyalty() -> None:
    orders = fix("orders.py")
    orders = sub(orders, "FREE_SHIPPING_CENTS: int = 10000\n", 'FREE_SHIPPING_CENTS: int = 10000\nPOINTS_PERCENT: dict[str, int] = {"basic": 100, "silver": 150, "gold": 200}\n')
    orders = sub(orders, "        points: int = subtotal // 100\n", "        points: int = goods * POINTS_PERCENT.get(customer.tier, 100) // 10000\n")
    orders = sub(
        orders,
        '        order.status = "cancelled"\n',
        '        order.status = "cancelled"\n'
        "        owner: int = self.customers.points(order.cust_id)\n"
        "        self.customers.add_points(order.cust_id, -min(order.points_earned, owner))\n",
    )
    add_task(
        task_id="bug-loyalty-points",
        difficulty="hard",
        category="bug",
        title="Loyalty points are wrong",
        description=(
            "Bug report: customers complain about loyalty points. They earn points on money they did not "
            "pay, gold and silver members do not get their bonus, and points from cancelled orders are kept. "
            "Find and fix it. Rules: points for an order = goods actually paid (subtotal minus all discounts; "
            "tax and shipping never count) in cents times the tier percentage (basic 100, silver 150, gold "
            "200) divided by 10000, rounded down; Order.points_earned records it and the customer balance "
            "grows by it. Cancelling an order takes its points back, but a balance never goes below 0."
        ),
        acceptance="points follow paid goods and tier, cancel revokes them, balance floor 0",
        src_files=["src/orders.py", "src/customers.py"],
        tests=LOYALTY_TESTS,
        reference={"src/orders.py": orders},
    )


PERF_TESTS = PREAMBLE + '''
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
'''


def _perf() -> None:
    reports = fix("reports.py")
    start = reports.index("def top_customers")
    end = reports.index("def render_report")
    block = '''def top_customers(orders: list[Order], n: int = 3) -> list[tuple[str, int]]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status != "cancelled":
            totals[order.cust_id] = totals.get(order.cust_id, 0) + order.total
    ranked: list[tuple[str, int]] = sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))
    return ranked[: max(n, 0)]


'''
    reports = reports[:start] + block + reports[end:]
    add_task(
        task_id="perf-top-customers",
        difficulty="hard",
        category="perf",
        title="top_customers is far too slow on big data",
        description=(
            "Performance bug in reports.py: top_customers takes many seconds on a large order list. "
            "It must give exactly the same results as now (cancelled orders ignored, sorted by total "
            "descending then customer id, at most n entries, n=0 gives an empty list) but finish well under "
            "one second for 30,000 orders from 4,000 customers. Keep the other report functions correct "
            "and fast too."
        ),
        acceptance="same results, under 1s on 30k orders",
        src_files=["src/reports.py"],
        tests=PERF_TESTS,
        reference={"src/reports.py": reports},
    )


BACKORDER_TESTS = PREAMBLE + '''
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
        self.assertTrue(receipt.startswith("Order #1 (2026-01-01) backordered\\n"))
        self.assertIn("  E x4 @ $10.00 = $40.00 [2 backordered]\\n", receipt + "\\n")

    def test_mixed_and_normal_orders(self) -> None:
        svc = make_e()
        normal = svc.place_order("c1", [("A", 1), ("B", 2)])
        self.assertEqual(normal.status, "placed")
        self.assertTrue(all(line.backordered == 0 for line in normal.lines))
        self.assertNotIn("backordered", svc.receipt(normal.id).split("\\n", 1)[1])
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
'''


def _backorders() -> None:
    models = fix("models.py")
    models = sub(models, "    taxable: bool = True\n\n\n@dataclass\nclass Customer", "    taxable: bool = True\n    backorder_limit: int = 0\n    backordered: int = 0\n\n\n@dataclass\nclass Customer")
    models = sub(models, "    line_cents: int\n    taxable: bool = True\n", "    line_cents: int\n    taxable: bool = True\n    backordered: int = 0\n")
    catalog = fix("catalog.py")
    start = catalog.index("    def reserve(")
    catalog = catalog[:start] + '''    def reserve(self, sku: str, qty: int) -> int:
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            raise ValueError("quantity must be a positive integer")
        product: Product = self.get(sku)
        if product.stock >= qty:
            product.stock -= qty
            return 0
        short: int = qty - product.stock
        if product.backordered + short > product.backorder_limit:
            raise ValueError("out of stock")
        product.stock = 0
        product.backordered += short
        return short

    def release(self, sku: str, qty: int, backordered: int = 0) -> None:
        product: Product = self.get(sku)
        product.stock += qty - backordered
        product.backordered -= backordered
'''
    orders = fix("orders.py")
    orders = sub(
        orders,
        "            self.catalog.reserve(sku, qty)\n            lines.append(\n                OrderLine(sku, qty, product.price_cents, product.price_cents * qty, product.taxable)\n            )\n            weight += product.weight_g * qty\n",
        "            short: int = self.catalog.reserve(sku, qty)\n            lines.append(\n                OrderLine(sku, qty, product.price_cents, product.price_cents * qty, product.taxable, short)\n            )\n            weight += product.weight_g * (qty - short)\n",
    )
    orders = sub(orders, "            coupon=coupon,\n            points_earned=points,\n", '            coupon=coupon,\n            points_earned=points,\n            status="backordered" if any(line.backordered for line in lines) else "placed",\n')
    orders = sub(orders, 'if order.status != "placed":\n            raise ValueError("cannot cancel")', 'if order.status not in ("placed", "backordered"):\n            raise ValueError("cannot cancel")')
    orders = sub(orders, "            self.catalog.release(line.sku, line.qty)\n        order.status", "            self.catalog.release(line.sku, line.qty, line.backordered)\n        order.status")
    orders = sub(
        orders,
        '            rows.append(\n                f"  {line.sku} x{line.qty} @ {_money(line.unit_cents)} = {_money(line.line_cents)}"\n            )\n',
        '            row: str = f"  {line.sku} x{line.qty} @ {_money(line.unit_cents)} = {_money(line.line_cents)}"\n            if line.backordered:\n                row += f" [{line.backordered} backordered]"\n            rows.append(row)\n',
    )
    reports = fix("reports.py") + '''

def backorder_totals(orders: list[Order]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status == "cancelled":
            continue
        for line in order.lines:
            if line.backordered:
                totals[line.sku] = totals.get(line.sku, 0) + line.backordered
    return dict(sorted(totals.items()))
'''
    add_task(
        task_id="feature-backorders",
        difficulty="hard",
        category="feature",
        title="Allow backorders on selected products",
        description=(
            "Feature: products can be sold beyond their stock. Product gets backorder_limit: int = 0 (most "
            "units that may be backordered in total) and backordered: int = 0 (units currently owed); "
            "OrderLine gets backordered: int = 0. Catalog.reserve(sku, qty) now returns how many of the "
            "units were backordered: units come from stock first, the rest are backordered; if that would "
            "exceed the product's backorder_limit it raises ValueError('out of stock') and changes nothing. "
            "Catalog.release(sku, qty, backordered=0) puts qty - backordered back into stock and reduces "
            "the product's backordered count by backordered. In place_order each line records its "
            "backordered units, shipping weight counts only units that were in stock, and an order with any "
            "backordered unit has status 'backordered' (otherwise 'placed'). cancel_order accepts 'placed' "
            "and 'backordered' orders and releases each line with its backordered count. Receipt lines with "
            "backordered units end with ' [N backordered]'. Add reports.backorder_totals(orders): a dict "
            "of sku to backordered units over non-cancelled orders, sorted by sku. Everything else is unchanged."
        ),
        acceptance="backorder support across models, catalog, orders and reports",
        src_files=["src/models.py", "src/catalog.py", "src/orders.py", "src/reports.py"],
        tests=BACKORDER_TESTS,
        reference={
            "src/models.py": models,
            "src/catalog.py": catalog,
            "src/orders.py": orders,
            "src/reports.py": reports,
        },
    )


def build() -> None:
    _extract_receipt()
    _refund_bug()
    _loyalty()
    _perf()
    _backorders()
