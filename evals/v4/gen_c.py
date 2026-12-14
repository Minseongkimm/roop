"""v4 tasks 12-15: bundles, tax allocation, multi-currency, order amendments."""

from __future__ import annotations

from gen_lib import PREAMBLE, add_task, baseline_block, fix, sub
from gen_a import AST_HELPERS


BUNDLE_TESTS = PREAMBLE + '''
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
'''


def _bundles() -> None:
    models = sub(fix("models.py"), "    taxable: bool = True\n\n\n@dataclass\nclass Customer", "    taxable: bool = True\n    components: tuple[tuple[str, int], ...] = ()\n\n\n@dataclass\nclass Customer")
    catalog = '''"""Products and stock."""

from __future__ import annotations

from src.models import Product


class Catalog:
    def __init__(self, products: list[Product]) -> None:
        self._products: dict[str, Product] = {item.sku: item for item in products}

    def get(self, sku: str) -> Product:
        if sku not in self._products:
            raise ValueError("unknown product")
        return self._products[sku]

    def add_bundle(self, sku: str, name: str, components: dict[str, int], price_cents: int) -> Product:
        if sku in self._products:
            raise ValueError("duplicate product")
        if not components:
            raise ValueError("empty bundle")
        weight: int = 0
        for part_sku, need in sorted(components.items()):
            if not isinstance(need, int) or isinstance(need, bool) or need <= 0:
                raise ValueError("quantity must be a positive integer")
            part: Product = self.get(part_sku)
            if part.components:
                raise ValueError("nested bundle")
            weight += part.weight_g * need
        bundle: Product = Product(
            sku, name, price_cents, weight, 0, True, components=tuple(sorted(components.items()))
        )
        self._products[sku] = bundle
        return bundle

    def stock(self, sku: str) -> int:
        product: Product = self.get(sku)
        if product.components:
            return min(self.get(part).stock // need for part, need in product.components)
        return product.stock

    def reserve(self, sku: str, qty: int) -> None:
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            raise ValueError("quantity must be a positive integer")
        product: Product = self.get(sku)
        if product.components:
            if any(self.get(part).stock < need * qty for part, need in product.components):
                raise ValueError("out of stock")
            for part, need in product.components:
                self.get(part).stock -= need * qty
            return
        if product.stock < qty:
            raise ValueError("out of stock")
        product.stock -= qty

    def release(self, sku: str, qty: int) -> None:
        product: Product = self.get(sku)
        if product.components:
            for part, need in product.components:
                self.get(part).stock += need * qty
            return
        product.stock += qty
'''
    reports = fix("reports.py") + '''

def component_totals(orders: list[Order], catalog: Catalog) -> dict[str, int]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status == "cancelled":
            continue
        for line in order.lines:
            product = catalog.get(line.sku)
            parts = product.components or ((line.sku, 1),)
            for part, need in parts:
                totals[part] = totals.get(part, 0) + need * line.qty
    return dict(sorted(totals.items()))
'''
    reports = sub(reports, "from src.models import Order\n", "from src.catalog import Catalog\nfrom src.models import Order\n")
    add_task(
        task_id="feature-bundles",
        difficulty="hard",
        category="feature",
        title="Sell product bundles made of other products",
        description=(
            "Feature: bundles. Product gets components: tuple[tuple[str, int], ...] = () (component sku and "
            "units needed, sorted by sku). Add Catalog.add_bundle(sku, name, components, price_cents) where "
            "components is a dict of sku to units: it registers and returns a Product whose price is "
            "price_cents, whose weight_g is the sum of its components' weights, taxable=True, stock 0 "
            "(unused) and the sorted components tuple. It raises ValueError('duplicate product') for an "
            "existing sku, ValueError('empty bundle') for no components, ValueError('unknown product') for an "
            "unknown component, ValueError('nested bundle') if a component is itself a bundle and "
            "ValueError('quantity must be a positive integer') for a bad unit count, and registers nothing "
            "when it fails. Catalog.stock(bundle) is the number of complete bundles that the components allow. "
            "Catalog.reserve(bundle, qty) takes qty times each component from stock all-or-nothing "
            "(ValueError('out of stock') and no change if any component is short); Catalog.release gives the "
            "components back. Bundles are then orderable and cancellable with place_order/cancel_order as "
            "normal products (receipt shows the bundle sku, not its components). Add "
            "reports.component_totals(orders, catalog): dict of component sku to units consumed by "
            "non-cancelled orders, bundle lines expanded, plain lines counted as themselves, sorted by sku."
        ),
        acceptance="bundles work across models, catalog, orders and reports",
        src_files=["src/models.py", "src/catalog.py", "src/orders.py", "src/reports.py"],
        tests=BUNDLE_TESTS,
        reference={"src/models.py": models, "src/catalog.py": catalog, "src/reports.py": reports},
    )


TAX_TESTS = PREAMBLE + '''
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
'''


def _tax() -> None:
    models = sub(fix("models.py"), "    line_cents: int\n    taxable: bool = True\n", "    line_cents: int\n    taxable: bool = True\n    discount_cents: int = 0\n    tax_cents: int = 0\n")
    pricing = fix("pricing.py") + '''

def allocate(total: int, weights: list[int]) -> list[int]:
    if total == 0:
        return [0 for _ in weights]
    whole: int = sum(weights)
    if whole <= 0:
        raise ValueError("no weights")
    parts: list[int] = [total * weight // whole for weight in weights]
    left: int = total - sum(parts)
    ranked: list[int] = sorted(range(len(weights)), key=lambda i: (-(total * weights[i] % whole), i))
    for index in ranked[:left]:
        parts[index] += 1
    return parts
'''
    orders = fix("orders.py")
    orders = sub(orders, "from src.pricing import coupon_discount, line_tax, tier_discount", "from src.pricing import allocate, coupon_discount, line_tax, tier_discount")
    orders = sub(
        orders,
        "        tax: int = 0\n        for line in lines:\n            if line.taxable:\n                tax += line_tax(line.line_cents)\n",
        "        tax: int = 0\n        shares: list[int] = allocate(discount, [line.line_cents for line in lines])\n"
        "        for line, share in zip(lines, shares):\n            line.discount_cents = share\n"
        "            if line.taxable:\n                line.tax_cents = line_tax(line.line_cents - share)\n                tax += line.tax_cents\n",
    )
    start = orders.index("    def refund(")
    end = orders.index("    def receipt(")
    refund = '''    def refund(self, order_id: int, returns: dict[str, int]) -> int:
        order: Order = self._get(order_id)
        if order.status not in ("placed", "partially_refunded"):
            raise ValueError("cannot refund")
        picked: list[tuple[OrderLine, int, int]] = []
        for sku, qty in returns.items():
            if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                raise ValueError("quantity must be a positive integer")
            matching: list[OrderLine] = [line for line in order.lines if line.sku == sku]
            if not matching:
                raise ValueError("not in order")
            before: int = order.returned.get(sku, 0)
            if before + qty > matching[0].qty:
                raise ValueError("cannot refund more than purchased")
            picked.append((matching[0], before, qty))
        amount: int = 0
        for line, before, qty in picked:
            amount += self._paid_share(line, before + qty) - self._paid_share(line, before)
            self.catalog.release(line.sku, qty)
            order.returned[line.sku] = before + qty
        order.refunded += amount
        done: bool = all(order.returned.get(line.sku, 0) >= line.qty for line in order.lines)
        order.status = "refunded" if done else "partially_refunded"
        return amount

    def _paid_share(self, line: OrderLine, returned: int) -> int:
        paid: int = line.line_cents - line.discount_cents + line.tax_cents
        return paid if returned == line.qty else paid * returned // line.qty

'''
    orders = orders[:start] + refund + orders[end:]
    reports = fix("reports.py") + '''

def tax_by_day(orders: list[Order]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status != "cancelled":
            totals[order.day] = totals.get(order.day, 0) + order.tax
    return dict(sorted(totals.items()))
'''
    add_task(
        task_id="tax-allocation",
        difficulty="hard",
        category="expert",
        title="Allocate discounts per line before tax and refund from per-line amounts",
        description=(
            "New money rules. (1) pricing.allocate(total, weights) -> list[int] splits total across weights "
            "by the largest-remainder method: each part starts at floor(total*w/sum(weights)), then the "
            "leftover cents go one each to the parts with the largest fractional remainders "
            "(total*w % sum(weights)), ties to the earlier index; total 0 gives all zeros; a zero weight "
            "sum with a positive total raises ValueError('no weights'). (2) OrderLine gets discount_cents "
            "and tax_cents (default 0). place_order spreads the order discount over the lines with "
            "allocate(discount, line amounts), and each taxable line's tax is line_tax of its net amount "
            "(line_cents - discount_cents); order.tax is the sum of the line taxes (untaxed lines have 0). "
            "Totals otherwise as before. (3) refund works from what each line paid, paid = line_cents - "
            "discount_cents + tax_cents: after r of q units are returned the line has refunded paid if r == "
            "q, else paid*r//q (integer floor); a call refunds the sum over its lines of the new minus the "
            "old cumulative amount. Returning more of a product than was bought raises "
            "ValueError('cannot refund more than purchased') before anything changes. The order becomes "
            "'refunded' when every unit is back, else 'partially_refunded'; a full return in any number of "
            "calls refunds exactly total minus shipping. (4) Add reports.tax_by_day(orders): day to the sum "
            "of order.tax over non-cancelled orders, sorted by day."
        ),
        acceptance="largest-remainder allocation, per-line tax on net amounts, exact per-line refunds",
        src_files=["src/models.py", "src/pricing.py", "src/orders.py", "src/reports.py"],
        tests=TAX_TESTS,
        reference={
            "src/models.py": models,
            "src/pricing.py": pricing,
            "src/orders.py": orders,
            "src/reports.py": reports,
        },
    )


CURRENCY_TESTS = PREAMBLE + baseline_block() + '''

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
        self.assertEqual(format_money(123456, "EUR"), "\\u20ac1234.56")
        self.assertEqual(format_money(1500, "KRW"), "\\u20a91500")
        self.assertEqual(format_money(-12, "KRW"), "-\\u20a912")
        self.assertEqual(format_money(-5, "EUR"), "-\\u20ac0.05")
        self.assertEqual(format_money(0, "KRW"), "\\u20a90")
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
            "Order #1 (2026-01-01) placed\\n  B x1 @ \\u20a93250 = \\u20a93250\\nSubtotal: \\u20a93250\\n"
            "Discount: -\\u20a90\\nTax: \\u20a9260\\nShipping: \\u20a96955\\nTotal: \\u20a910465",
        )
        eur = svc.place_order("c1", [("A", 1)], None, "domestic", "2026-01-01", currency="EUR")
        self.assertEqual((eur.subtotal, eur.tax, eur.shipping, eur.total), (1799, 144, 482, 2425))
        self.assertEqual(
            svc.receipt(eur.id),
            "Order #2 (2026-01-01) placed\\n  A x1 @ \\u20ac17.99 = \\u20ac17.99\\nSubtotal: \\u20ac17.99\\n"
            "Discount: -\\u20ac0.00\\nTax: \\u20ac1.44\\nShipping: \\u20ac4.82\\nTotal: \\u20ac24.25",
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
            f"Orders: 1\\nRevenue: \\u20a9{orders[1].total}\\nAverage: \\u20a9{orders[1].total}\\n  2026-01-01: \\u20a9{orders[1].total}",
        )
        usd = reports.render_report(orders)
        self.assertTrue(usd.startswith("Orders: 2\\nRevenue: $"))
'''


def _currency() -> None:
    currency = '''"""Currency conversion and formatting."""

from __future__ import annotations

SYMBOLS: dict[str, str] = {"USD": "$", "EUR": "\\u20ac", "KRW": "\\u20a9"}
DECIMALS: dict[str, int] = {"USD": 2, "EUR": 2, "KRW": 0}


def convert(usd_cents: int, rate: tuple[int, int]) -> int:
    numerator, denominator = rate
    return (2 * usd_cents * numerator + denominator) // (2 * denominator)


def format_money(cents: int, currency: str) -> str:
    if currency not in SYMBOLS:
        raise ValueError("unknown currency")
    sign: str = "-" if cents < 0 else ""
    cents = abs(cents)
    if DECIMALS[currency] == 0:
        return f"{sign}{SYMBOLS[currency]}{cents}"
    return f"{sign}{SYMBOLS[currency]}{cents // 100}.{cents % 100:02d}"
'''
    models = sub(fix("models.py"), "    refunded: int = 0\n", "    refunded: int = 0\n    currency: str = \"USD\"\n") if False else fix("models.py")
    models = models.replace("    returned: dict[str, int] = field(default_factory=dict)\n", "    returned: dict[str, int] = field(default_factory=dict)\n    currency: str = \"USD\"\n")
    pricing = fix("pricing.py")
    pricing = sub(pricing, "def coupon_discount(code: str | None, amount: int) -> int:", "def coupon_discount(code: str | None, amount: int, flat_cents: int = 500) -> int:")
    pricing = sub(pricing, "        return min(500, amount)", "        return min(flat_cents, amount)")
    orders = fix("orders.py")
    orders = sub(orders, "from src.customers import CustomerRegistry\n", "from src.currency import convert, format_money\nfrom src.customers import CustomerRegistry\n")
    # constructor
    orders = sub(
        orders,
        "    def __init__(self, catalog: Catalog, customers: CustomerRegistry) -> None:\n",
        "    def __init__(\n        self,\n        catalog: Catalog,\n        customers: CustomerRegistry,\n        rates: dict[str, tuple[int, int]] | None = None,\n    ) -> None:\n"
        '        self.rates: dict[str, tuple[int, int]] = {**(rates or {}), "USD": (1, 1)}\n',
    )
    orders = sub(orders, '        day: str = "2026-01-01",\n    ) -> Order:\n        customer: Customer = self.customers.get(cust_id)\n',
                 '        day: str = "2026-01-01",\n        currency: str = "USD",\n    ) -> Order:\n        customer: Customer = self.customers.get(cust_id)\n        if currency not in self.rates:\n            raise ValueError("unknown currency")\n        rate: tuple[int, int] = self.rates[currency]\n')
    orders = sub(orders, "        weight: int = 0\n        for sku, qty in items:", "        weight: int = 0\n        usd_cents: int = 0\n        for sku, qty in items:")
    orders = sub(
        orders,
        "            lines.append(\n                OrderLine(sku, qty, product.price_cents, product.price_cents * qty, product.taxable)\n            )\n            weight += product.weight_g * qty\n",
        "            unit: int = convert(product.price_cents, rate)\n            lines.append(OrderLine(sku, qty, unit, unit * qty, product.taxable))\n            weight += product.weight_g * qty\n            usd_cents += product.price_cents * qty\n",
    )
    orders = sub(orders, "        discount += coupon_discount(coupon, subtotal - discount)\n", "        discount += coupon_discount(coupon, subtotal - discount, convert(500, rate))\n")
    orders = sub(
        orders,
        "        shipping: int = 0 if goods >= FREE_SHIPPING_CENTS else shipping_cost(weight, zone)\n",
        "        free_from: int = convert(FREE_SHIPPING_CENTS, rate)\n        shipping: int = 0 if goods >= free_from else convert(shipping_cost(weight, zone), rate)\n",
    )
    orders = sub(orders, "        points: int = subtotal // 100\n", "        points: int = usd_cents // 100\n")
    orders = sub(orders, "            coupon=coupon,\n            points_earned=points,\n", "            coupon=coupon,\n            points_earned=points,\n            currency=currency,\n")
    start = orders.index("    def receipt(")
    end = orders.index("    def _get(")
    receipt = '''    def receipt(self, order_id: int) -> str:
        order: Order = self._get(order_id)
        money = lambda cents: format_money(cents, order.currency)  # noqa: E731
        rows: list[str] = [f"Order #{order.id} ({order.day}) {order.status}"]
        for line in order.lines:
            rows.append(f"  {line.sku} x{line.qty} @ {money(line.unit_cents)} = {money(line.line_cents)}")
        rows.append(f"Subtotal: {money(order.subtotal)}")
        rows.append(f"Discount: -{money(order.discount)}")
        rows.append(f"Tax: {money(order.tax)}")
        rows.append(f"Shipping: {money(order.shipping)}")
        rows.append(f"Total: {money(order.total)}")
        return "\\n".join(rows)

'''
    orders = orders[:start] + receipt + orders[end:]
    # drop the now unused _money helper
    from gen_lib import cut_def
    orders = cut_def(orders, "_money")
    reports = fix("reports.py")
    reports = sub(reports, "from src.models import Order\n", "from src.currency import format_money\nfrom src.models import Order\n")
    reports = sub(
        reports,
        'def daily_totals(orders: list[Order]) -> dict[str, int]:\n    totals: dict[str, int] = {}\n    for order in orders:\n        if order.status == "cancelled":\n            continue\n',
        'def daily_totals(orders: list[Order], currency: str = "USD") -> dict[str, int]:\n    totals: dict[str, int] = {}\n    for order in orders:\n        if order.status == "cancelled" or order.currency != currency:\n            continue\n',
    )
    start = reports.index("def render_report")
    reports = reports[:start] + '''def revenue_by_currency(orders: list[Order]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for order in orders:
        if order.status != "cancelled":
            totals[order.currency] = totals.get(order.currency, 0) + order.total
    return dict(sorted(totals.items()))


def render_report(orders: list[Order], currency: str = "USD") -> str:
    live: list[Order] = [o for o in orders if o.status != "cancelled" and o.currency == currency]
    revenue: int = sum(order.total for order in live)
    average: int = _round_half_up(revenue, len(live)) if live else 0
    rows: list[str] = [
        f"Orders: {len(live)}",
        f"Revenue: {format_money(revenue, currency)}",
        f"Average: {format_money(average, currency)}",
    ]
    for day, total in daily_totals(orders, currency).items():
        rows.append(f"  {day}: {format_money(total, currency)}")
    return "\\n".join(rows)
'''
    add_task(
        task_id="multi-currency",
        difficulty="hard",
        category="expert",
        title="Orders in several currencies",
        description=(
            "Feature: multi-currency orders, all integer math with half-up rounding (x.5 rounds up). "
            "New module src/currency.py: convert(usd_cents, rate) where rate is a (numerator, denominator) "
            "pair, returning round-half-up(usd_cents*numerator/denominator); and format_money(cents, "
            "currency) giving '$12.34' for USD, '\\u20ac12.34' for EUR and '\\u20a91234' for KRW (KRW has no "
            "decimals and no separators), a leading '-' for negatives, and ValueError('unknown currency') "
            "otherwise. OrderService(catalog, customers, rates=None) takes a dict of currency to rate "
            "(USD is always (1,1)). place_order gets a last keyword parameter currency='USD'; an unknown "
            "currency raises ValueError('unknown currency') before any stock is reserved. In a foreign "
            "currency each product's unit price is convert(price_cents, rate) and line amount = unit*qty; "
            "the tier discount and coupon are computed on those converted amounts (coupon FIVE is worth "
            "convert(500, rate), still capped by the amount); tax stays 8% per line of the converted "
            "line amount; shipping is convert(shipping_cost(weight, zone), rate); free shipping applies "
            "when goods after discount are >= convert(10000, rate). Order gets currency. Loyalty points are "
            "always computed from the USD prices (sum of price_cents*qty) // 100, never from converted "
            "amounts. Receipts format every amount with format_money in the order's currency. "
            "reports.revenue_by_currency(orders) gives currency to total over non-cancelled orders sorted by "
            "currency; daily_totals(orders, currency='USD') and render_report(orders, currency='USD') only "
            "include orders in that currency and format with format_money. USD behavior must stay identical."
        ),
        acceptance="multi-currency pricing, receipts and reports with exact integer math",
        src_files=["src/currency.py", "src/models.py", "src/pricing.py", "src/orders.py", "src/reports.py"],
        tests=CURRENCY_TESTS,
        reference={
            "src/currency.py": currency,
            "src/models.py": models,
            "src/pricing.py": pricing,
            "src/orders.py": orders,
            "src/reports.py": reports,
        },
    )


AMEND_TESTS = PREAMBLE + '''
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
'''


def _amend() -> None:
    models = fix("models.py")
    models = models.replace(
        "    returned: dict[str, int] = field(default_factory=dict)\n",
        '    returned: dict[str, int] = field(default_factory=dict)\n    zone: str = "domestic"\n    revision: int = 0\n    history: list[tuple[int, int]] = field(default_factory=list)\n',
    )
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
        lines, amounts = self._quote(customer, items, coupon, zone)
        self._reserve_all(lines)
        subtotal, discount, tax, shipping = amounts
        total: int = subtotal - discount + tax + shipping
        order: Order = Order(
            id=self._next_id,
            cust_id=cust_id,
            day=day,
            lines=lines,
            subtotal=subtotal,
            discount=discount,
            tax=tax,
            shipping=shipping,
            total=total,
            coupon=coupon,
            points_earned=subtotal // 100,
            zone=zone,
            history=[(0, total)],
        )
        self._next_id += 1
        self.orders[order.id] = order
        self.customers.add_points(cust_id, order.points_earned)
        return order

    def amend_order(self, order_id: int, items: list[tuple[str, int]]) -> Order:
        order: Order = self._get(order_id)
        if order.status != "placed":
            raise ValueError("cannot amend")
        customer: Customer = self.customers.get(order.cust_id)
        lines, amounts = self._quote(customer, items, order.coupon, order.zone)
        for old in order.lines:
            self.catalog.release(old.sku, old.qty)
        try:
            self._reserve_all(lines)
        except ValueError:
            for old in order.lines:
                self.catalog.reserve(old.sku, old.qty)
            raise
        subtotal, discount, tax, shipping = amounts
        points: int = subtotal // 100
        self.customers.add_points(order.cust_id, points - order.points_earned)
        order.lines = lines
        order.subtotal, order.discount, order.tax, order.shipping = subtotal, discount, tax, shipping
        order.total = subtotal - discount + tax + shipping
        order.points_earned = points
        order.revision += 1
        order.history.append((order.revision, order.total))
        return order

    def _quote(
        self, customer: Customer, items: list[tuple[str, int]], coupon: str | None, zone: str
    ) -> tuple[list[OrderLine], tuple[int, int, int, int]]:
        if not items:
            raise ValueError("empty order")
        lines: list[OrderLine] = []
        weight: int = 0
        for sku, qty in items:
            if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                raise ValueError("quantity must be a positive integer")
            product: Product = self.catalog.get(sku)
            lines.append(
                OrderLine(sku, qty, product.price_cents, product.price_cents * qty, product.taxable)
            )
            weight += product.weight_g * qty
        subtotal: int = sum(line.line_cents for line in lines)
        discount: int = tier_discount(customer.tier, subtotal)
        discount += coupon_discount(coupon, subtotal - discount)
        tax: int = sum(line_tax(line.line_cents) for line in lines if line.taxable)
        goods: int = subtotal - discount
        shipping: int = 0 if goods >= FREE_SHIPPING_CENTS else shipping_cost(weight, zone)
        return lines, (subtotal, discount, tax, shipping)

    def _reserve_all(self, lines: list[OrderLine]) -> None:
        done: list[OrderLine] = []
        try:
            for line in lines:
                self.catalog.reserve(line.sku, line.qty)
                done.append(line)
        except ValueError:
            for line in done:
                self.catalog.release(line.sku, line.qty)
            raise

'''
    orders = orders[:start] + block + orders[end:]
    add_task(
        task_id="order-amend",
        difficulty="hard",
        category="expert",
        title="Amend a placed order atomically",
        description=(
            "Feature: OrderService.amend_order(order_id, items) replaces the contents of an existing order "
            "and returns the same Order object. Only orders with status 'placed' can be amended "
            "(ValueError('cannot amend') otherwise; ValueError('unknown order') for a bad id). The new items "
            "go through the same validation as place_order (same error messages, 'empty order' for no "
            "items); the order's units count as available while checking stock, so raising A from 8 to 10 "
            "works when only 2 are left. Prices are recomputed exactly like a brand new place_order with "
            "the order's own stored coupon, zone and day and the customer's current tier, so the result "
            "equals a fresh order with the same items. Stock follows the change, the customer's points change "
            "by (new points - old points_earned) and points_earned is updated. Any failure must leave stock, "
            "points and the order completely untouched. Order gets zone (stored at placement), revision "
            "(0 at placement, +1 per successful amendment) and history: a list of (revision, total) starting "
            "with (0, total) at placement and appended on every amendment. Existing behavior of other "
            "methods must not change."
        ),
        acceptance="atomic order amendments priced like a fresh order",
        src_files=["src/models.py", "src/orders.py", "src/customers.py"],
        tests=AMEND_TESTS,
        reference={"src/models.py": models, "src/orders.py": orders},
    )


def build() -> None:
    _bundles()
    _tax()
    _currency()
    _amend()
