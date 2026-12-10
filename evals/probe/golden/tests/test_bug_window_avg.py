import unittest

from src.stats import moving_average


class TestMovingAverage(unittest.TestCase):
    def test_basic_windows_include_the_last_one(self) -> None:
        self.assertEqual(moving_average([1, 2, 3, 4], 2), [1.5, 2.5, 3.5])
        self.assertEqual(moving_average([1, 2, 3], 3), [2.0])
        self.assertEqual(moving_average([5, 5, 5], 1), [5.0, 5.0, 5.0])

    def test_results_are_floats_not_floor_divided(self) -> None:
        result = moving_average([2, 4], 2)
        self.assertEqual(result, [3.0])
        self.assertIsInstance(result[0], float)
        self.assertEqual(moving_average([1, 2], 2), [1.5])

    def test_short_or_empty_input(self) -> None:
        self.assertEqual(moving_average([1, 2], 5), [])
        self.assertEqual(moving_average([], 3), [])

    def test_bad_window(self) -> None:
        for bad in (0, -2, 1.5, True, "2"):
            with self.assertRaises(ValueError):
                moving_average([1, 2, 3], bad)


if __name__ == "__main__":
    unittest.main()
