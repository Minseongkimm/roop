import unittest
from unittest import mock

from src.cart import checkout_total
from src.discounts import discount_cents
from src.tax import tax_cents


class TestRefactor(unittest.TestCase):
    def test_behavior_is_unchanged(self) -> None:
        self.assertEqual(checkout_total([(1000, 1)], "US"), 1000)
        self.assertEqual(checkout_total([(1000, 2), (333, 3)], "DE"), 3569)
        self.assertEqual(checkout_total([(1000, 1)], "FR", "SAVE10"), 1080)
        self.assertEqual(checkout_total([(300, 1)], "KR", "FLAT5"), 0)
        self.assertEqual(checkout_total([(999, 1)], "KR"), 1099)
        self.assertEqual(checkout_total([], "DE"), 0)

    def test_errors_are_unchanged(self) -> None:
        with self.assertRaises(ValueError):
            checkout_total([(100, 1)], "US", "NOPE")
        with self.assertRaises(ValueError):
            checkout_total([(100, 1)], "ZZ")

    def test_new_modules(self) -> None:
        self.assertEqual(discount_cents(1000, None), 0)
        self.assertEqual(discount_cents(1999, "SAVE10"), 199)
        self.assertEqual(discount_cents(300, "FLAT5"), 300)
        self.assertEqual(discount_cents(900, "FLAT5"), 500)
        with self.assertRaises(ValueError):
            discount_cents(100, "NOPE")
        self.assertEqual(tax_cents(1000, "DE"), 190)
        self.assertEqual(tax_cents(999, "KR"), 100)
        self.assertEqual(tax_cents(1000, "US"), 0)
        with self.assertRaises(ValueError):
            tax_cents(100, "ZZ")

    def test_cart_delegates_to_the_new_modules(self) -> None:
        with mock.patch("src.cart.discount_cents", return_value=100) as disc, mock.patch(
            "src.cart.tax_cents", return_value=7
        ) as tax:
            self.assertEqual(checkout_total([(1000, 1)], "DE", "SAVE10"), 907)
        disc.assert_called_once_with(1000, "SAVE10")
        tax.assert_called_once_with(900, "DE")


if __name__ == "__main__":
    unittest.main()
