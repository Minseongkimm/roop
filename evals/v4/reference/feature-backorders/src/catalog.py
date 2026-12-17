"""Products and stock."""

from __future__ import annotations

from src.models import Product


class Catalog:
    def __init__(self, products: list[Product]) -> None:
        self._products: dict[str, Product] = {item.sku: item for item in products}

    def get(self, sku: str) -> Product:
        if sku not in self._products:
            raise ValueError("unknown product")
        return self._products[sku]

    def stock(self, sku: str) -> int:
        return self.get(sku).stock

    def reserve(self, sku: str, qty: int) -> int:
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
