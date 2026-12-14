"""Records for the small shop service."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Product:
    sku: str
    name: str
    price_cents: int
    weight_g: int
    stock: int
    taxable: bool = True


@dataclass
class Customer:
    cust_id: str
    email: str
    tier: str = "basic"
    points: int = 0


@dataclass
class OrderLine:
    sku: str
    qty: int
    unit_cents: int
    line_cents: int
    taxable: bool = True


@dataclass
class Order:
    id: int
    cust_id: str
    day: str
    lines: list[OrderLine]
    subtotal: int
    discount: int
    tax: int
    shipping: int
    total: int
    status: str = "placed"
    coupon: str | None = None
    points_earned: int = 0
    refunded: int = 0
    returned: dict[str, int] = field(default_factory=dict)
    zone: str = "domestic"
    revision: int = 0
    history: list[tuple[int, int]] = field(default_factory=list)
