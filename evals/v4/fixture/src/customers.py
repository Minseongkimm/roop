"""Customer registry and loyalty points."""

from __future__ import annotations

from src.models import Customer


class CustomerRegistry:
    def __init__(self) -> None:
        self._by_id: dict[str, Customer] = {}

    def add(self, cust_id: str, email: str, tier: str = "basic") -> Customer:
        if cust_id in self._by_id:
            raise ValueError("duplicate customer")
        customer: Customer = Customer(cust_id=cust_id, email=email, tier=tier)
        self._by_id[cust_id] = customer
        return customer

    def get(self, cust_id: str) -> Customer:
        if cust_id not in self._by_id:
            raise ValueError("unknown customer")
        return self._by_id[cust_id]

    def add_points(self, cust_id: str, points: int) -> None:
        self.get(cust_id).points += points

    def points(self, cust_id: str) -> int:
        return self.get(cust_id).points
