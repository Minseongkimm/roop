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
