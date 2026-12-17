import unittest

from src.intervals import free_slots, merge_intervals


class TestMerge(unittest.TestCase):
    def test_merge_basic(self) -> None:
        self.assertEqual(merge_intervals([(5, 8), (1, 3), (2, 4)]), [(1, 4), (5, 8)])
        self.assertEqual(merge_intervals([(1, 3), (3, 5)]), [(1, 5)])
        self.assertEqual(merge_intervals([(1, 10), (2, 3)]), [(1, 10)])
        self.assertEqual(merge_intervals([]), [])
        self.assertEqual(merge_intervals([[2, 2]]), [(2, 2)])

    def test_merge_gap(self) -> None:
        self.assertEqual(merge_intervals([(1, 2), (4, 5)]), [(1, 2), (4, 5)])
        self.assertEqual(merge_intervals([(1, 2), (4, 5)], gap=2), [(1, 5)])
        self.assertEqual(merge_intervals([(1, 2), (5, 6)], gap=2), [(1, 2), (5, 6)])

    def test_input_is_not_modified_and_output_is_tuples(self) -> None:
        data = [[5, 8], [1, 3], [2, 4]]
        result = merge_intervals(data)
        self.assertEqual(data, [[5, 8], [1, 3], [2, 4]])
        self.assertTrue(all(isinstance(item, tuple) for item in result))

    def test_invalid(self) -> None:
        with self.assertRaises(ValueError):
            merge_intervals([(3, 1)])


class TestFreeSlots(unittest.TestCase):
    def test_free_slots(self) -> None:
        self.assertEqual(free_slots([(2, 4), (6, 8)], 0, 10), [(0, 2), (4, 6), (8, 10)])
        self.assertEqual(free_slots([(0, 10)], 0, 10), [])
        self.assertEqual(free_slots([], 3, 7), [(3, 7)])
        self.assertEqual(free_slots([(0, 5), (5, 10)], 0, 10), [])

    def test_clipping_and_outside(self) -> None:
        self.assertEqual(free_slots([(-5, 2), (8, 20)], 0, 10), [(2, 8)])
        self.assertEqual(free_slots([(20, 30)], 0, 10), [(0, 10)])
        self.assertEqual(free_slots([(-9, -1)], 0, 10), [(0, 10)])

    def test_zero_length_and_invalid(self) -> None:
        self.assertEqual(free_slots([], 5, 5), [])
        with self.assertRaises(ValueError):
            free_slots([], 5, 1)


if __name__ == "__main__":
    unittest.main()
