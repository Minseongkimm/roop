"""Customer registry and loyalty points."""

from __future__ import annotations

from src.models import Customer


class CustomerRegistry:
    def __init__(self) -> None:
        self._by_id: dict[str, Customer] = {}

    def add(self, customer_id: str, email: str, tier: str = "basic") -> Customer:
        if customer_id in self._by_id:
            raise ValueError("duplicate customer")
        customer: Customer = Customer(customer_id=customer_id, email=email, tier=tier)
        self._by_id[customer_id] = customer
        return customer

    def get(self, customer_id: str) -> Customer:
        if customer_id not in self._by_id:
            raise ValueError("unknown customer")
        return self._by_id[customer_id]

    def add_points(self, customer_id: str, points: int) -> None:
        self.get(customer_id).points += points

    def points(self, customer_id: str) -> int:
        return self.get(customer_id).points
