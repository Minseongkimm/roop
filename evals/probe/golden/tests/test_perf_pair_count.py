import signal
import time
import unittest
from collections import Counter
from math import comb

from src.pairs import count_pairs


def expected(nums, target):
    counts = Counter(nums)
    total = 0
    for value, number in counts.items():
        other = target - value
        if other == value:
            total += comb(number, 2)
        elif value < other and other in counts:
            total += number * counts[other]
    return total


class TestCountPairs(unittest.TestCase):
    def test_small_cases(self) -> None:
        self.assertEqual(count_pairs([1, 2, 3, 4], 5), 2)
        self.assertEqual(count_pairs([2, 2, 2], 4), 3)
        self.assertEqual(count_pairs([], 3), 0)
        self.assertEqual(count_pairs([5], 10), 0)
        self.assertEqual(count_pairs([1, -1, 0, 0, 2, -2], 0), 3)

    def test_large_input_is_fast(self) -> None:
        nums = [i % 1000 for i in range(200_000)]
        want = expected(nums, 1000)

        def too_slow(signum, frame):  # a naive O(n^2) would run for many minutes
            raise AssertionError("count_pairs is too slow for 200,000 numbers")

        has_alarm = hasattr(signal, "SIGALRM")
        if has_alarm:
            signal.signal(signal.SIGALRM, too_slow)
            signal.alarm(8)
        try:
            started = time.perf_counter()
            got = count_pairs(nums, 1000)
            elapsed = time.perf_counter() - started
        finally:
            if has_alarm:
                signal.alarm(0)
        self.assertEqual(got, want)
        self.assertLess(elapsed, 2.0)


if __name__ == "__main__":
    unittest.main()
