from __future__ import annotations


class ValidationError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))
        self.errors = list(errors)


def validate_order(order):
    return order
