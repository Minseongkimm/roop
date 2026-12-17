"""Order placement, cancellation, refunds, receipts."""

from __future__ import annotations

from src.catalog import Catalog
from src.customers import CustomerRegistry
from src.models import Customer, Order, OrderLine, Product
from src.pricing import coupon_discount, line_tax, tier_discount
from src.shipping import shipping_cost

FREE_SHIPPING_CENTS: int = 10000


def _money(cents: int) -> str:
    sign: str = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}${cents // 100}.{cents % 100:02d}"


def _half_up(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


class OrderService:
    def __init__(self, catalog: Catalog, customers: CustomerRegistry) -> None:
        self.catalog: Catalog = catalog
        self.customers: CustomerRegistry = customers
        self.orders: dict[int, Order] = {}
        self._next_id: int = 1

    def place_order(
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
        subtotal: int = sum(line.line_cents for line in lines)
        discount: int = tier_discount(customer.tier, subtotal)
        discount += coupon_discount(coupon, subtotal - discount)
        tax: int = 0
        for line in lines:
            if line.taxable:
                tax += line_tax(line.line_cents)
        goods: int = subtotal - discount
        shipping: int = 0 if goods >= FREE_SHIPPING_CENTS else shipping_cost(weight, zone)
        total: int = goods + tax + shipping
        points: int = subtotal // 100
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
            points_earned=points,
        )
        self._next_id += 1
        self.orders[order.id] = order
        self.customers.add_points(cust_id, points)
        return order

    def cancel_order(self, order_id: int) -> Order:
        order: Order = self._get(order_id)
        if order.status != "placed":
            raise ValueError("cannot cancel")
        for line in order.lines:
            self.catalog.release(line.sku, line.qty)
        order.status = "cancelled"
        return order

    def refund(self, order_id: int, returns: dict[str, int]) -> int:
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
            amount += _half_up((before + qty) * numerator, denominator) - _half_up(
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

    def receipt(self, order_id: int) -> str:
        order: Order = self._get(order_id)
        rows: list[str] = [f"Order #{order.id} ({order.day}) {order.status}"]
        for line in order.lines:
            rows.append(
                f"  {line.sku} x{line.qty} @ {_money(line.unit_cents)} = {_money(line.line_cents)}"
            )
        rows.append(f"Subtotal: {_money(order.subtotal)}")
        rows.append(f"Discount: -{_money(order.discount)}")
        rows.append(f"Tax: {_money(order.tax)}")
        rows.append(f"Shipping: {_money(order.shipping)}")
        rows.append(f"Total: {_money(order.total)}")
        return "\n".join(rows)

    def _get(self, order_id: int) -> Order:
        if order_id not in self.orders:
            raise ValueError("unknown order")
        return self.orders[order_id]
