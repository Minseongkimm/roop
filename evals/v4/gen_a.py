"""v4 tasks 1-6: refactors and the stock-leak bug."""

from __future__ import annotations

import re

from gen_lib import PREAMBLE, add_task, baseline_block, cut_def, fix, sub

AST_HELPERS = '''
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
'''


def _extract_money() -> None:
    money = '''"""Shared money helpers."""

from __future__ import annotations


def round_half_up(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


def fmt_money(cents: int) -> str:
    sign: str = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}${cents // 100}.{cents % 100:02d}"
'''
    pricing = cut_def(fix("pricing.py"), "_round_half_up").replace("_round_half_up(", "round_half_up(")
    pricing = sub(pricing, "from __future__ import annotations\n", "from __future__ import annotations\n\nfrom src.money import round_half_up\n")
    shipping = cut_def(fix("shipping.py"), "_round_half_up").replace("_round_half_up(", "round_half_up(")
    shipping = sub(shipping, "from __future__ import annotations\n", "from __future__ import annotations\n\nfrom src.money import round_half_up\n")
    reports = cut_def(cut_def(fix("reports.py"), "_round_half_up"), "fmt_money").replace("_round_half_up(", "round_half_up(")
    reports = sub(reports, "from src.models import Order\n", "from src.models import Order\nfrom src.money import fmt_money, round_half_up\n")
    orders = cut_def(fix("orders.py"), "_money").replace("_money(", "fmt_money(")
    orders = sub(orders, "from src.models import", "from src.money import fmt_money\nfrom src.models import")
    tests = PREAMBLE + AST_HELPERS + baseline_block() + '''

class MoneyModule(unittest.TestCase):
    def test_round_half_up(self) -> None:
        from src.money import round_half_up

        self.assertEqual(round_half_up(5, 2), 3)
        self.assertEqual(round_half_up(7, 2), 4)
        self.assertEqual(round_half_up(1, 3), 0)
        self.assertEqual(round_half_up(2, 3), 1)
        self.assertEqual(round_half_up(0, 5), 0)
        self.assertEqual(round_half_up(10, 4), 3)

    def test_fmt_money(self) -> None:
        from src.money import fmt_money

        self.assertEqual(fmt_money(5), "$0.05")
        self.assertEqual(fmt_money(-1234), "-$12.34")
        self.assertEqual(fmt_money(100000), "$1000.00")

    def test_no_duplicate_definitions_left(self) -> None:
        banned = {"_round_half_up", "round_half_up", "_money", "fmt_money"}
        for module in ("pricing.py", "shipping.py", "orders.py", "reports.py"):
            self.assertEqual(banned & set(top_level_functions(module)), set(), module)

    def test_modules_use_the_shared_module(self) -> None:
        for module in ("pricing.py", "shipping.py", "orders.py", "reports.py"):
            self.assertTrue(contains("src.money", source(module)), f"{module} does not import src.money")
'''
    add_task(
        task_id="extract-money-module",
        difficulty="medium",
        category="refactor",
        title="Extract shared money helpers into src/money.py",
        description=(
            "Refactor with no behavior change. pricing.py, shipping.py and reports.py each define their "
            "own copy of the half-up rounding helper, and orders.py and reports.py each define a money "
            "formatter. Create src/money.py exposing round_half_up(numerator, denominator) and "
            "fmt_money(cents), make pricing, shipping, orders and reports import and use them, and delete "
            "every duplicate definition. All current outputs, receipts and error messages must stay identical."
        ),
        acceptance="one shared money module, no duplicate helpers, behavior unchanged",
        src_files=["src/money.py", "src/pricing.py", "src/shipping.py", "src/orders.py", "src/reports.py"],
        tests=tests,
        reference={
            "src/money.py": money,
            "src/pricing.py": pricing,
            "src/shipping.py": shipping,
            "src/reports.py": reports,
            "src/orders.py": orders,
        },
    )


def _shared_quantity() -> None:
    validation = '''"""Shared input checks."""

from __future__ import annotations


def check_quantity(qty: object) -> int:
    if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
        raise ValueError("quantity must be a positive integer")
    return qty
'''
    pattern = re.compile(
        r"^( *)if not isinstance\(qty, int\) or isinstance\(qty, bool\) or qty <= 0:\n *raise ValueError\(\"quantity must be a positive integer\"\)",
        re.M,
    )
    catalog = pattern.sub(r"\1check_quantity(qty)", fix("catalog.py"))
    catalog = sub(catalog, "from src.models import Product\n", "from src.models import Product\nfrom src.validation import check_quantity\n")
    orders = pattern.sub(r"\1check_quantity(qty)", fix("orders.py"))
    orders = sub(orders, "from src.pricing import", "from src.validation import check_quantity\nfrom src.pricing import")
    tests = PREAMBLE + AST_HELPERS + baseline_block() + '''

class SharedCheck(unittest.TestCase):
    def test_check_quantity(self) -> None:
        from src.validation import check_quantity

        self.assertEqual(check_quantity(3), 3)
        for bad in (0, -1, True, False, "3", 2.0, None):
            with self.assertRaises(ValueError) as ctx:
                check_quantity(bad)
            self.assertEqual(str(ctx.exception), "quantity must be a positive integer")

    def test_message_and_type_test_exist_once(self) -> None:
        text = "".join(path.read_text(encoding="utf-8") for path in sorted(SRC.glob("*.py")))
        self.assertEqual(text.count("quantity must be a positive integer"), 1)
        self.assertLessEqual(text.count("isinstance(qty, bool)"), 1)

    def test_callers_use_it(self) -> None:
        self.assertTrue(contains("check_quantity", source("catalog.py")), "catalog.py does not use check_quantity")
        self.assertGreaterEqual(source("orders.py").count("check_quantity"), 3)

    def test_entry_points_still_reject_bad_quantities(self) -> None:
        svc = make()
        with self.assertRaises(ValueError):
            svc.catalog.reserve("A", 0)
        with self.assertRaises(ValueError):
            svc.place_order("c1", [("A", True)])
        svc.place_order("c1", [("A", 2)])
        with self.assertRaises(ValueError):
            svc.refund(1, {"A": 0})
'''
    add_task(
        task_id="shared-quantity-check",
        difficulty="medium",
        category="refactor",
        title="Replace copy-pasted quantity validation with one helper",
        description=(
            "Refactor with no behavior change. The same quantity validation block (an isinstance check "
            "that raises ValueError('quantity must be a positive integer')) is copy-pasted in "
            "Catalog.reserve and twice in orders.py. Add src/validation.py with check_quantity(qty) that "
            "returns the quantity or raises that same ValueError, and use it in all three places so the "
            "message and the isinstance test appear only once in the whole of src/."
        ),
        acceptance="single shared quantity check, behavior unchanged",
        src_files=["src/validation.py", "src/catalog.py", "src/orders.py"],
        tests=tests,
        reference={"src/validation.py": validation, "src/catalog.py": catalog, "src/orders.py": orders},
    )


def _dedupe_reports() -> None:
    reports = fix("reports.py")
    start = reports.index("def daily_totals")
    end = reports.index("def top_customers")
    block = '''def group_totals(orders: list[Order], pairs: Callable[[Order], Iterable[tuple[str, int]]]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status == "cancelled":
            continue
        for key, amount in pairs(order):
            totals[key] = totals.get(key, 0) + amount
    return dict(sorted(totals.items()))


def daily_totals(orders: list[Order]) -> dict[str, int]:
    return group_totals(orders, lambda order: [(order.day, order.total)])


def product_totals(orders: list[Order]) -> dict[str, int]:
    return group_totals(orders, lambda order: [(line.sku, line.line_cents) for line in order.lines])


def customer_totals(orders: list[Order]) -> dict[str, int]:
    return group_totals(orders, lambda order: [(order.cust_id, order.total)])


'''
    reports = reports[:start] + block + reports[end:]
    reports = sub(reports, "from src.models import Order\n", "from collections.abc import Callable, Iterable\n\nfrom src.models import Order\n")
    tests = PREAMBLE + AST_HELPERS + baseline_block() + '''

class GroupTotals(unittest.TestCase):
    def test_group_totals_helper(self) -> None:
        from src import reports

        svc = make()
        svc.place_order("c1", [("A", 1)])
        svc.place_order("c3", [("B", 2), ("D", 1)])
        svc.place_order("c1", [("B", 1)])
        svc.cancel_order(3)
        orders = list(svc.orders.values())
        by_len = reports.group_totals(orders, lambda order: [(f"n{len(order.lines)}", order.total)])
        self.assertEqual(list(by_len), ["n1", "n2"])
        self.assertEqual(by_len["n1"], orders[0].total)
        self.assertEqual(by_len["n2"], orders[1].total)
        self.assertEqual(reports.group_totals([], lambda order: [("x", 1)]), {})
        multi = reports.group_totals(orders, lambda order: [("a", 1), ("b", 2), ("a", 3)])
        self.assertEqual(multi, {"a": 8, "b": 4})

    def test_the_three_reports_have_no_loops_of_their_own(self) -> None:
        tree = ast.parse(source("reports.py"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in {
                "daily_totals",
                "product_totals",
                "customer_totals",
            }:
                loops = [item for item in ast.walk(node) if isinstance(item, (ast.For, ast.While))]
                self.assertEqual(loops, [], node.name)
                self.assertIn("group_totals", ast.unparse(node), node.name)
'''
    add_task(
        task_id="dedupe-report-totals",
        difficulty="medium",
        category="refactor",
        title="Replace three copies of the grouping loop with a shared helper",
        description=(
            "Refactor with no behavior change, only in reports.py. daily_totals, product_totals and "
            "customer_totals repeat the same loop (skip cancelled orders, add amounts per key, return a "
            "dict sorted by key). Add a public helper group_totals(orders, pairs) where pairs(order) "
            "returns an iterable of (key, amount) pairs for that order, and rewrite the three functions "
            "as one-line calls to it so none of them contains its own loop."
        ),
        acceptance="shared group_totals helper, three reports delegate to it",
        src_files=["src/reports.py"],
        tests=tests,
        reference={"src/reports.py": reports},
    )


def _rename() -> None:
    def rename(text: str) -> str:
        return text.replace("cust_id", "customer_id")

    tests = PREAMBLE + AST_HELPERS + baseline_block() + '''

class Rename(unittest.TestCase):
    def test_keyword_arguments_and_attributes(self) -> None:
        from src.models import Customer, Order

        svc = make()
        svc.customers.add(customer_id="c9", email="c9@example.com", tier="gold")
        self.assertEqual(svc.customers.get(customer_id="c9").customer_id, "c9")
        svc.customers.add_points(customer_id="c9", points=7)
        self.assertEqual(svc.customers.points(customer_id="c9"), 7)
        order = svc.place_order(customer_id="c1", items=[("B", 2)])
        self.assertEqual(order.customer_id, "c1")
        self.assertFalse(hasattr(order, "cust_id"))
        self.assertEqual(Customer(customer_id="x", email="x@e").customer_id, "x")
        self.assertIn("customer_id", Order.__dataclass_fields__)
        self.assertNotIn("cust_id", Order.__dataclass_fields__)

    def test_reports_still_group_by_customer(self) -> None:
        from src import reports

        svc = make()
        svc.place_order("c1", [("A", 1)])
        svc.place_order("c2", [("A", 2)])
        svc.place_order("c1", [("B", 1)])
        orders = list(svc.orders.values())
        self.assertEqual(sorted(reports.customer_totals(orders)), ["c1", "c2"])
        self.assertEqual(reports.top_customers(orders, 1)[0][0], "c2")

    def test_old_name_is_gone_everywhere(self) -> None:
        for path in sorted(SRC.glob("*.py")):
            self.assertFalse(contains("cust_id", path.read_text(encoding="utf-8")), f"cust_id still in {path.name}")
'''
    add_task(
        task_id="rename-customer-id",
        difficulty="medium",
        category="refactor",
        title="Rename cust_id to customer_id across the code base",
        description=(
            "Refactor with no behavior change. Rename the identifier cust_id to customer_id everywhere: "
            "the Customer and Order fields, every function and method parameter (so keyword calls like "
            "place_order(customer_id=..., items=...) and CustomerRegistry.add(customer_id=...) work), "
            "local variables and report code. The string 'cust_id' must not appear anywhere in src/ afterwards."
        ),
        acceptance="cust_id fully renamed, keyword calls work, behavior unchanged",
        src_files=["src/models.py", "src/customers.py", "src/orders.py", "src/reports.py"],
        tests=tests,
        reference={
            "src/models.py": rename(fix("models.py")),
            "src/customers.py": rename(fix("customers.py")),
            "src/orders.py": rename(fix("orders.py")),
            "src/reports.py": rename(fix("reports.py")),
        },
    )


STOCK_LEAK_TESTS = PREAMBLE + baseline_block() + '''

def snapshot(svc: OrderService):
    return ([svc.catalog.stock(s) for s in "ABCD"], svc.customers.points("c1"), len(svc.orders))


class FailedOrdersLeaveNoTrace(unittest.TestCase):
    def check(self, items, message, coupon=None, zone="domestic") -> None:
        svc = make()
        before = snapshot(svc)
        with self.assertRaises(ValueError) as ctx:
            svc.place_order("c1", items, coupon, zone)
        self.assertEqual(str(ctx.exception), message)
        self.assertEqual(snapshot(svc), before)
        ok = svc.place_order("c1", [("B", 1)])
        self.assertEqual(ok.id, 1)

    def test_out_of_stock_on_a_later_line(self) -> None:
        self.check([("B", 5), ("A", 11)], "out of stock")

    def test_unknown_product_on_a_later_line(self) -> None:
        self.check([("B", 5), ("Z", 1)], "unknown product")

    def test_bad_quantity_on_a_later_line(self) -> None:
        self.check([("B", 5), ("A", 0)], "quantity must be a positive integer")

    def test_bad_coupon(self) -> None:
        self.check([("B", 5), ("A", 1)], "bad coupon", coupon="NOPE")

    def test_unknown_zone(self) -> None:
        self.check([("A", 1), ("B", 2)], "unknown zone", zone="moon")

    def test_same_product_twice_over_stock(self) -> None:
        self.check([("A", 6), ("A", 6)], "out of stock")

    def test_success_still_reserves(self) -> None:
        svc = make()
        svc.place_order("c1", [("A", 2), ("B", 3)])
        self.assertEqual(svc.catalog.stock("A"), 8)
        self.assertEqual(svc.catalog.stock("B"), 97)
'''


def _stock_leak() -> None:
    orders = fix("orders.py")
    old = orders[orders.index("        lines: list[OrderLine] = []"): orders.index("        points: int = subtotal // 100")]
    new = '''        lines: list[OrderLine] = []
        reserved: list[tuple[str, int]] = []
        weight: int = 0
        try:
            for sku, qty in items:
                if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                    raise ValueError("quantity must be a positive integer")
                product: Product = self.catalog.get(sku)
                self.catalog.reserve(sku, qty)
                reserved.append((sku, qty))
                lines.append(
                    OrderLine(sku, qty, product.price_cents, product.price_cents * qty, product.taxable)
                )
                weight += product.weight_g * qty
            subtotal: int = sum(line.line_cents for line in lines)
            discount: int = tier_discount(customer.tier, subtotal)
            discount += coupon_discount(coupon, subtotal - discount)
            tax: int = 0
            for line in lines:
                if line.taxable:
                    tax += line_tax(line.line_cents)
            goods: int = subtotal - discount
            shipping: int = 0 if goods >= FREE_SHIPPING_CENTS else shipping_cost(weight, zone)
        except ValueError:
            for sku, qty in reversed(reserved):
                self.catalog.release(sku, qty)
            raise
        total: int = goods + tax + shipping
'''
    orders = orders.replace(old, new)
    add_task(
        task_id="bug-stock-leak",
        difficulty="medium",
        category="bug",
        title="Failed orders leave stock missing",
        description=(
            "Bug report: after some orders are rejected, products show less stock than they should, and "
            "order numbers sometimes skip. Find the cause and fix it so that any order that is rejected "
            "(for any reason) leaves the system exactly as it was before the call: stock, loyalty points "
            "and the order list. Successful orders must behave as before."
        ),
        acceptance="rejected orders leave stock, points and order ids untouched",
        src_files=["src/orders.py", "src/catalog.py"],
        tests=STOCK_LEAK_TESTS,
        reference={"src/orders.py": orders},
    )


def _split_place_order() -> None:
    orders = fix("orders.py")
    start = orders.index("    def place_order(")
    end = orders.index("    def cancel_order")
    block = '''    def place_order(
        self,
        cust_id: str,
        items: list[tuple[str, int]],
        coupon: str | None = None,
        zone: str = "domestic",
        day: str = "2026-01-01",
    ) -> Order:
        customer: Customer = self.customers.get(cust_id)
        if not items:
            raise ValueError("empty order")
        lines, weight = self._reserve_lines(items)
        subtotal: int = sum(line.line_cents for line in lines)
        discount: int = self._discount(customer, subtotal, coupon)
        goods: int = subtotal - discount
        shipping: int = 0 if goods >= FREE_SHIPPING_CENTS else shipping_cost(weight, zone)
        tax: int = self._tax(lines)
        order: Order = self._record(cust_id, day, lines, (subtotal, discount, tax, shipping), coupon)
        self.customers.add_points(cust_id, order.points_earned)
        return order

    def _reserve_lines(self, items: list[tuple[str, int]]) -> tuple[list[OrderLine], int]:
        lines: list[OrderLine] = []
        weight: int = 0
        for sku, qty in items:
            if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                raise ValueError("quantity must be a positive integer")
            product: Product = self.catalog.get(sku)
            self.catalog.reserve(sku, qty)
            lines.append(
                OrderLine(sku, qty, product.price_cents, product.price_cents * qty, product.taxable)
            )
            weight += product.weight_g * qty
        return lines, weight

    def _discount(self, customer: Customer, subtotal: int, coupon: str | None) -> int:
        discount: int = tier_discount(customer.tier, subtotal)
        return discount + coupon_discount(coupon, subtotal - discount)

    def _tax(self, lines: list[OrderLine]) -> int:
        return sum(line_tax(line.line_cents) for line in lines if line.taxable)

    def _record(
        self,
        cust_id: str,
        day: str,
        lines: list[OrderLine],
        amounts: tuple[int, int, int, int],
        coupon: str | None,
    ) -> Order:
        subtotal, discount, tax, shipping = amounts
        order: Order = Order(
            id=self._next_id,
            cust_id=cust_id,
            day=day,
            lines=lines,
            subtotal=subtotal,
            discount=discount,
            tax=tax,
            shipping=shipping,
            total=subtotal - discount + tax + shipping,
            coupon=coupon,
            points_earned=subtotal // 100,
        )
        self._next_id += 1
        self.orders[order.id] = order
        return order

'''
    orders = orders[:start] + block + orders[end:]
    tests = PREAMBLE + AST_HELPERS + baseline_block() + '''

class SplitPlaceOrder(unittest.TestCase):
    def test_place_order_is_short(self) -> None:
        sizes = function_sizes("orders.py")
        self.assertLessEqual(sizes["place_order"], 25, sizes)

    def test_no_function_is_long(self) -> None:
        sizes = function_sizes("orders.py")
        too_long = {name: size for name, size in sizes.items() if size > 30}
        self.assertEqual(too_long, {})

    def test_logic_moved_into_helpers(self) -> None:
        self.assertGreaterEqual(len(function_sizes("orders.py")), 10)

    def test_public_methods_still_exist(self) -> None:
        for name in ("place_order", "cancel_order", "refund", "receipt"):
            self.assertTrue(callable(getattr(OrderService, name)), name)
'''
    add_task(
        task_id="split-place-order",
        difficulty="hard",
        category="refactor",
        title="Split the place_order god function",
        description=(
            "Refactor with no behavior change, only in orders.py. OrderService.place_order does "
            "everything in one long method. Split it into small, well named helper methods so that "
            "place_order itself is at most 25 lines (from its def line to its last line, blank lines and "
            "comments included), no function in orders.py is longer than 30 lines, and orders.py ends up "
            "with at least three more functions than it has now. Do not change any result, error message "
            "or call signature."
        ),
        acceptance="place_order <= 25 lines, no function over 30 lines, behavior unchanged",
        src_files=["src/orders.py"],
        tests=tests,
        reference={"src/orders.py": orders},
    )


def build() -> None:
    _extract_money()
    _shared_quantity()
    _dedupe_reports()
    _rename()
    _stock_leak()
    _split_place_order()
