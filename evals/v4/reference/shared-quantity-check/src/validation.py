"""Shared input checks."""

from __future__ import annotations


def check_quantity(qty: object) -> int:
    if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
        raise ValueError("quantity must be a positive integer")
    return qty
