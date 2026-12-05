import copy
import unittest

from src.orders import ValidationError, validate_order


def good():
    return {
        "id": " A-1 ",
        "email": "  Ada@Example.COM ",
        "items": [{"sku": "x", "qty": 2, "price_cents": 150}, {"sku": "y", "qty": 1, "price_cents": 0}],
        "coupon": " save10 ",
    }


class TestValidateOrder(unittest.TestCase):
    def test_normalizes_a_good_order(self) -> None:
        source = good()
        before = copy.deepcopy(source)
        result = validate_order(source)
        self.assertEqual(source, before)  # input untouched
        self.assertEqual(
            result,
            {
                "id": "A-1",
                "email": "ada@example.com",
                "items": [{"sku": "x", "qty": 2, "price_cents": 150}, {"sku": "y", "qty": 1, "price_cents": 0}],
                "coupon": "SAVE10",
                "total_cents": 300,
            },
        )

    def test_coupon_is_optional(self) -> None:
        for order in (good(), good()):
            order.pop("coupon")
            self.assertIsNone(validate_order(order)["coupon"])
        order = good()
        order["coupon"] = None
        self.assertIsNone(validate_order(order)["coupon"])

    def test_collects_every_error_in_order(self) -> None:
        order = {
            "id": "  ",
            "email": "nope",
            "items": [{"sku": "", "qty": 0, "price_cents": -1}, {"sku": "ok", "qty": True, "price_cents": 1.5}],
            "coupon": "ab",
        }
        with self.assertRaises(ValidationError) as caught:
            validate_order(order)
        self.assertEqual(
            caught.exception.errors,
            [
                ("id", "required"),
                ("email", "invalid"),
                ("items[0].sku", "required"),
                ("items[0].qty", "invalid"),
                ("items[0].price_cents", "invalid"),
                ("items[1].qty", "invalid"),
                ("items[1].price_cents", "invalid"),
                ("coupon", "invalid"),
            ],
        )

    def test_missing_fields(self) -> None:
        with self.assertRaises(ValidationError) as caught:
            validate_order({})
        self.assertEqual(
            caught.exception.errors, [("id", "required"), ("email", "required"), ("items", "required")]
        )
        with self.assertRaises(ValidationError) as caught:
            validate_order({"id": "a", "email": "a@b.co", "items": []})
        self.assertEqual(caught.exception.errors, [("items", "required")])

    def test_email_rules(self) -> None:
        for email in ("a@b", "@b.co", "a@@b.co", "a b.co", 5):
            order = good()
            order["email"] = email
            with self.subTest(email=email):
                with self.assertRaises(ValidationError) as caught:
                    validate_order(order)
                self.assertEqual(caught.exception.errors, [("email", "invalid")])

    def test_coupon_rules(self) -> None:
        for coupon in ("abc", "abcdefghijklm", "sa-ve", 12345, ""):
            order = good()
            order["coupon"] = coupon
            with self.subTest(coupon=coupon):
                with self.assertRaises(ValidationError) as caught:
                    validate_order(order)
                self.assertEqual(caught.exception.errors, [("coupon", "invalid")])

    def test_not_a_dict(self) -> None:
        for value in (None, [], "order"):
            with self.assertRaises(ValidationError) as caught:
                validate_order(value)
            self.assertEqual(caught.exception.errors, [("order", "invalid")])


if __name__ == "__main__":
    unittest.main()
