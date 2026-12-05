import sys
import threading
import unittest

from src.limiter import SlidingWindowLimiter


class FakeClock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class TestSlidingWindowLimiter(unittest.TestCase):
    def test_limit_then_deny_then_expire_exactly_at_the_boundary(self) -> None:
        clock = FakeClock()
        limiter = SlidingWindowLimiter(2, 10, clock)
        self.assertTrue(limiter.allow("a"))
        clock.now += 3
        self.assertTrue(limiter.allow("a"))
        self.assertFalse(limiter.allow("a"))
        clock.now = 109.999
        self.assertFalse(limiter.allow("a"))
        clock.now = 110.0  # first call (t=100) expires exactly now
        self.assertTrue(limiter.allow("a"))
        self.assertFalse(limiter.allow("a"))

    def test_denied_calls_are_not_recorded(self) -> None:
        clock = FakeClock()
        limiter = SlidingWindowLimiter(1, 10, clock)
        self.assertTrue(limiter.allow("a"))
        for _ in range(5):
            clock.now += 1
            self.assertFalse(limiter.allow("a"))
        clock.now = 110.0
        self.assertTrue(limiter.allow("a"))

    def test_keys_are_independent(self) -> None:
        clock = FakeClock()
        limiter = SlidingWindowLimiter(1, 10, clock)
        self.assertTrue(limiter.allow("a"))
        self.assertTrue(limiter.allow("b"))
        self.assertFalse(limiter.allow("a"))
        self.assertFalse(limiter.allow("b"))

    def test_retry_after(self) -> None:
        clock = FakeClock()
        limiter = SlidingWindowLimiter(2, 10, clock)
        self.assertEqual(limiter.retry_after("a"), 0.0)
        limiter.allow("a")
        clock.now += 4
        limiter.allow("a")
        self.assertAlmostEqual(limiter.retry_after("a"), 6.0)
        self.assertAlmostEqual(limiter.retry_after("a"), 6.0)  # asking does not record or change anything
        clock.now += 5
        self.assertAlmostEqual(limiter.retry_after("a"), 1.0)
        clock.now += 1
        self.assertEqual(limiter.retry_after("a"), 0.0)
        self.assertTrue(limiter.allow("a"))

    def test_bad_arguments(self) -> None:
        clock = FakeClock()
        for limit, window in ((0, 1), (-1, 1), (True, 1), (1.5, 1), (1, 0), (1, -3), ("1", 1)):
            with self.subTest(limit=limit, window=window):
                with self.assertRaises(ValueError):
                    SlidingWindowLimiter(limit, window, clock)

    def test_threads_never_exceed_the_limit(self) -> None:
        clock = FakeClock()
        limiter = SlidingWindowLimiter(50, 60, clock)
        allowed = []
        previous = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        try:
            def work() -> None:
                count = 0
                for _ in range(100):
                    if limiter.allow("shared"):
                        count += 1
                allowed.append(count)

            threads = [threading.Thread(target=work) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        finally:
            sys.setswitchinterval(previous)
        self.assertEqual(sum(allowed), 50)


if __name__ == "__main__":
    unittest.main()
