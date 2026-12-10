#!/usr/bin/env python3
"""Generate evals/probe: 8 tiny, varied tasks with per-task fixtures, golden tests and references.

Each task has its own starting tree under fixtures/<id>/ (copied into the worker tree),
a hidden golden test under golden/tests/, and a reference overlay under reference/<id>/
that is for oracle checks only and is never given to the worker.

    python3 evals/probe/build_suite.py
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASKS: list[dict[str, object]] = []

INIT = ""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if text and not text.endswith("\n"):
        text += "\n"
    path.write_text(text, encoding="utf-8")


def add(
    *,
    task_id: str,
    category: str,
    difficulty: str,
    title: str,
    description: str,
    src_files: list[str],
    tests: str,
    fixture: dict[str, str],
    reference: dict[str, str],
) -> None:
    ident = task_id.replace("-", "_")
    write(ROOT / "golden" / "tests" / f"test_{ident}.py", tests)
    write(ROOT / "fixtures" / task_id / "src" / "__init__.py", INIT)
    for rel, text in fixture.items():
        write(ROOT / "fixtures" / task_id / rel, text)
    write(ROOT / "reference" / task_id / "src" / "__init__.py", INIT)
    for rel, text in reference.items():
        write(ROOT / "reference" / task_id / rel, text)
    TASKS.append(
        {
            "id": task_id,
            "category": category,
            "difficulty": difficulty,
            "title": title,
            "description": (
                "The project is a tiny Python package under src/. Implement only the source files "
                "listed below. Do NOT create or modify tests; golden tests are already provided. "
                + description
            ),
            "allow_paths": "src/**",
            "acceptance_criteria": title + "; unittest passes",
            "verify_command": f"python3 -m unittest discover -s tests -p test_{ident}.py -v",
            "protected_globs": [f"tests/test_{ident}.py"],
            "golden_test": f"golden/tests/test_{ident}.py",
            "split": "heldout",
            "src_files": src_files,
            "fixture": f"fixtures/{task_id}",
        }
    )


for _name in ("golden", "fixtures", "reference"):
    _target = ROOT / _name
    if _target.exists():
        shutil.rmtree(_target)

# --------------------------------------------------------------------------- 1 bug fix
add(
    task_id="bug-window-avg",
    category="단순 버그 수정",
    difficulty="easy",
    title="Fix moving_average",
    description=(
        "src/stats.py has moving_average(values, window) that returns wrong results. Fix it. "
        "It must return a list of floats: the mean of every consecutive full window of `values`, "
        "in order. If window is larger than len(values) or values is empty, return []. "
        "window must be an int >= 1 (not a bool), otherwise raise ValueError. Do not change the signature."
    ),
    src_files=["src/stats.py"],
    fixture={
        "src/stats.py": '''\
from __future__ import annotations


def moving_average(values, window):
    """Mean of each consecutive window of `values`."""
    result = []
    for i in range(len(values) - window):
        chunk = values[i : i + window]
        result.append(sum(chunk) // window)
    return result
''',
    },
    reference={
        "src/stats.py": '''\
from __future__ import annotations


def moving_average(values, window):
    if isinstance(window, bool) or not isinstance(window, int) or window < 1:
        raise ValueError("window must be an int >= 1")
    return [sum(values[i : i + window]) / window for i in range(len(values) - window + 1)]
''',
    },
    tests='''\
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
''',
)

# --------------------------------------------------------------------------- 2 parsing
add(
    task_id="parse-iso-duration",
    category="문자열/날짜 파싱 엣지케이스",
    difficulty="medium",
    title="Parse ISO-8601 durations",
    description=(
        "Implement parse_iso_duration(text) in src/durations.py. It returns the total number of seconds "
        "(an int, or a float when the seconds part has a fraction). Format: 'P', then either a single "
        "weeks component 'nW' (which cannot be combined with anything else) or an optional days component "
        "'nD', then an optional 'T' followed by hours 'nH', minutes 'nM', seconds 'nS' in exactly that "
        "order, each optional. At least one component is required, and 'T' must be followed by at least "
        "one time component. Numbers are non-negative integers; only the seconds component may have a "
        "decimal fraction like '1.5S' or '0.25S'. Units: W=604800, D=86400, H=3600, M=60, S=1. Uppercase only, "
        "no whitespace, no repeated or out-of-order components, and years/months (Y, or M before the T) are "
        "not supported. Any invalid string raises ValueError; a non-str argument raises TypeError."
    ),
    src_files=["src/durations.py"],
    fixture={
        "src/durations.py": '''\
from __future__ import annotations


def parse_iso_duration(text):
    raise NotImplementedError
''',
    },
    reference={
        "src/durations.py": '''\
from __future__ import annotations

import re

_WEEKS = re.compile(r"P(\\d+)W")
_FULL = re.compile(r"P(?:(\\d+)D)?(?:T(?:(\\d+)H)?(?:(\\d+)M)?(?:(\\d+(?:\\.\\d+)?)S)?)?")


def parse_iso_duration(text):
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    weeks = _WEEKS.fullmatch(text)
    if weeks:
        return int(weeks.group(1)) * 604800
    match = _FULL.fullmatch(text)
    if not match or text == "P" or text.endswith("T"):
        raise ValueError(f"invalid duration: {text!r}")
    days, hours, minutes, seconds = match.groups()
    total = int(days or 0) * 86400 + int(hours or 0) * 3600 + int(minutes or 0) * 60
    if seconds is not None:
        value = float(seconds) if "." in seconds else int(seconds)
        total += value
    return total
''',
    },
    tests='''\
import unittest

from src.durations import parse_iso_duration


class TestParseIsoDuration(unittest.TestCase):
    def test_valid_values(self) -> None:
        self.assertEqual(parse_iso_duration("PT1H30M"), 5400)
        self.assertEqual(parse_iso_duration("P1DT12H"), 129600)
        self.assertEqual(parse_iso_duration("P2W"), 1209600)
        self.assertEqual(parse_iso_duration("PT0S"), 0)
        self.assertEqual(parse_iso_duration("PT10M"), 600)
        self.assertEqual(parse_iso_duration("P1D"), 86400)
        self.assertEqual(parse_iso_duration("P3DT4H5M6S"), 3 * 86400 + 4 * 3600 + 5 * 60 + 6)

    def test_fractional_seconds_only(self) -> None:
        self.assertEqual(parse_iso_duration("PT1.5S"), 1.5)
        self.assertIsInstance(parse_iso_duration("PT1.5S"), float)
        self.assertEqual(parse_iso_duration("PT5M30.5S"), 330.5)
        self.assertEqual(parse_iso_duration("PT2S"), 2)
        self.assertIsInstance(parse_iso_duration("PT2S"), int)

    def test_invalid_values(self) -> None:
        bad = [
            "", "P", "PT", "P1DT", "1H", "PT1H2D", "PT30M1H", "P1W2D", "P1Y", "P1M", "pt1h", " PT1H",
            "PT1.5H", "PT-1S", "PT1S1S", "P1.5D", "P1DT1D", "PT1H ", "PTS", "P2WT1H",
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_iso_duration(text)

    def test_non_string(self) -> None:
        for value in (None, 5, b"PT1S"):
            with self.assertRaises(TypeError):
                parse_iso_duration(value)


if __name__ == "__main__":
    unittest.main()
''',
)

# --------------------------------------------------------------------------- 3 stateful
add(
    task_id="rate-limiter",
    category="상태/동시성 로직 (주입된 시계)",
    difficulty="hard",
    title="Sliding-window rate limiter",
    description=(
        "Implement class SlidingWindowLimiter(limit, window_seconds, clock) in src/limiter.py. `clock` is a "
        "zero-argument callable returning the current time in seconds (a float). allow(key) returns True and "
        "records the call when fewer than `limit` allowed calls exist for that key inside the window, "
        "otherwise returns False and records nothing. A recorded call at time t counts until now >= "
        "t + window_seconds (so exactly at t + window_seconds it no longer counts). Keys are independent. "
        "retry_after(key) returns 0.0 when a call would be allowed right now, otherwise the number of seconds "
        "until the oldest counted call expires (a float > 0); it never records anything. limit must be an int "
        ">= 1 (not a bool) and window_seconds a number > 0, otherwise ValueError. The limiter must be safe to "
        "call from several threads at once: concurrent allow() calls must never allow more than `limit` in a window."
    ),
    src_files=["src/limiter.py"],
    fixture={
        "src/limiter.py": '''\
from __future__ import annotations


class SlidingWindowLimiter:
    def __init__(self, limit, window_seconds, clock):
        raise NotImplementedError

    def allow(self, key):
        raise NotImplementedError

    def retry_after(self, key):
        raise NotImplementedError
''',
    },
    reference={
        "src/limiter.py": '''\
from __future__ import annotations

import threading
from collections import deque


class SlidingWindowLimiter:
    def __init__(self, limit, window_seconds, clock):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be an int >= 1")
        if isinstance(window_seconds, bool) or not isinstance(window_seconds, (int, float)) or window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._calls = {}
        self._lock = threading.Lock()

    def _prune(self, key, now):
        calls = self._calls.setdefault(key, deque())
        while calls and now >= calls[0] + self._window:
            calls.popleft()
        return calls

    def allow(self, key):
        with self._lock:
            now = self._clock()
            calls = self._prune(key, now)
            if len(calls) >= self._limit:
                return False
            calls.append(now)
            return True

    def retry_after(self, key):
        with self._lock:
            now = self._clock()
            calls = self._prune(key, now)
            if len(calls) < self._limit:
                return 0.0
            return float(calls[0] + self._window - now)
''',
    },
    tests='''\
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
''',
)

# --------------------------------------------------------------------------- 4 performance
add(
    task_id="perf-pair-count",
    category="성능 (O(n²) → 선형)",
    difficulty="medium",
    title="Count pairs fast",
    description=(
        "src/pairs.py has count_pairs(nums, target), which counts index pairs i < j with "
        "nums[i] + nums[j] == target. It is correct but far too slow. Keep exactly the same results "
        "(duplicates count as separate index pairs) and make it handle 200,000 numbers in well under "
        "2 seconds. Do not change the signature."
    ),
    src_files=["src/pairs.py"],
    fixture={
        "src/pairs.py": '''\
from __future__ import annotations


def count_pairs(nums, target):
    count = 0
    for i in range(len(nums)):
        for j in range(i + 1, len(nums)):
            if nums[i] + nums[j] == target:
                count += 1
    return count
''',
    },
    reference={
        "src/pairs.py": '''\
from __future__ import annotations

from collections import Counter


def count_pairs(nums, target):
    seen = Counter()
    count = 0
    for value in nums:
        count += seen[target - value]
        seen[value] += 1
    return count
''',
    },
    tests='''\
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
''',
)

# --------------------------------------------------------------------------- 5 refactor
add(
    task_id="refactor-tax-discount",
    category="2개 파일 이상 리팩터링 (동작 유지)",
    difficulty="hard",
    title="Split cart pricing into tax and discount modules",
    description=(
        "src/cart.py computes checkout_total with discount and tax logic inline. Refactor without changing "
        "behavior: move the discount rules into src/discounts.py as discount_cents(subtotal_cents, coupon) "
        "and the tax rules into src/tax.py as tax_cents(taxable_cents, country). src/cart.py must import both "
        "by name (`from src.discounts import discount_cents`, `from src.tax import tax_cents`) and "
        "checkout_total must call them. Every existing result, including the ValueError cases and the "
        "rounding, must stay identical. Create src/tax.py and src/discounts.py."
    ),
    src_files=["src/cart.py", "src/tax.py", "src/discounts.py"],
    fixture={
        "src/cart.py": '''\
from __future__ import annotations


def checkout_total(items, country, coupon=None):
    """items: list of (price_cents, qty). Returns the total in cents."""
    subtotal = 0
    for price, qty in items:
        subtotal += price * qty
    discount = 0
    if coupon == "SAVE10":
        discount = subtotal * 10 // 100
    elif coupon == "FLAT5":
        discount = min(500, subtotal)
    elif coupon is not None:
        raise ValueError("unknown coupon")
    taxable = subtotal - discount
    rates = {"US": 0, "DE": 19, "FR": 20, "KR": 10}
    if country not in rates:
        raise ValueError("unknown country")
    tax = (taxable * rates[country] + 50) // 100
    return taxable + tax
''',
    },
    reference={
        "src/cart.py": '''\
from __future__ import annotations

from src.discounts import discount_cents
from src.tax import tax_cents


def checkout_total(items, country, coupon=None):
    subtotal = 0
    for price, qty in items:
        subtotal += price * qty
    taxable = subtotal - discount_cents(subtotal, coupon)
    return taxable + tax_cents(taxable, country)
''',
        "src/discounts.py": '''\
from __future__ import annotations


def discount_cents(subtotal_cents, coupon):
    if coupon is None:
        return 0
    if coupon == "SAVE10":
        return subtotal_cents * 10 // 100
    if coupon == "FLAT5":
        return min(500, subtotal_cents)
    raise ValueError("unknown coupon")
''',
        "src/tax.py": '''\
from __future__ import annotations

RATES = {"US": 0, "DE": 19, "FR": 20, "KR": 10}


def tax_cents(taxable_cents, country):
    if country not in RATES:
        raise ValueError("unknown country")
    return (taxable_cents * RATES[country] + 50) // 100
''',
    },
    tests='''\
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
''',
)

# --------------------------------------------------------------------------- 6 algorithm
add(
    task_id="merge-intervals",
    category="알고리즘 (구간 병합)",
    difficulty="medium",
    title="Merge intervals and find free slots",
    description=(
        "Implement two functions in src/intervals.py. merge_intervals(intervals, gap=0): `intervals` is a "
        "list of (start, end) pairs of numbers; each must have start <= end, otherwise ValueError. Return a "
        "new sorted list of (start, end) tuples where intervals are merged whenever the next start <= the "
        "current end + gap (so touching intervals merge with gap=0). The input must not be modified; lists "
        "are accepted as pairs; an empty input returns []. free_slots(intervals, lo, hi): return the sorted "
        "list of (a, b) tuples inside [lo, hi] that are not covered by any interval (touching intervals "
        "leave no slot, zero-length slots are not returned, intervals are clipped to [lo, hi]); lo > hi "
        "raises ValueError."
    ),
    src_files=["src/intervals.py"],
    fixture={
        "src/intervals.py": '''\
from __future__ import annotations


def merge_intervals(intervals, gap=0):
    raise NotImplementedError


def free_slots(intervals, lo, hi):
    raise NotImplementedError
''',
    },
    reference={
        "src/intervals.py": '''\
from __future__ import annotations


def merge_intervals(intervals, gap=0):
    pairs = []
    for item in intervals:
        start, end = item
        if start > end:
            raise ValueError("start must be <= end")
        pairs.append((start, end))
    pairs.sort()
    merged = []
    for start, end in pairs:
        if merged and start <= merged[-1][1] + gap:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def free_slots(intervals, lo, hi):
    if lo > hi:
        raise ValueError("lo must be <= hi")
    slots = []
    cursor = lo
    for start, end in merge_intervals(intervals):
        if end <= lo or start >= hi:
            continue
        if start > cursor:
            slots.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < hi:
        slots.append((cursor, hi))
    return slots
''',
    },
    tests='''\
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
''',
)

# --------------------------------------------------------------------------- 7 validation
add(
    task_id="validate-order",
    category="에러 처리 / 입력 검증",
    difficulty="medium",
    title="Validate and normalize an order",
    description=(
        "Implement validate_order(order) in src/orders.py (ValidationError already exists there). It returns "
        "a new normalized dict {'id', 'email', 'items', 'coupon', 'total_cents'} or raises ValidationError "
        "whose .errors is the list of ALL problems found, as (field, message) tuples in the order checked: "
        "id, email, items (then each item in order: sku, qty, price_cents), coupon. Messages are exactly "
        "'required' (missing, None or empty) or 'invalid' (wrong type or value). Rules: id is a non-empty "
        "str after strip (stored stripped). email is a str; stripped and lowercased; it must contain exactly "
        "one '@' with a non-empty local part and a domain that contains a '.', else 'invalid'. items must be "
        "a non-empty list ('required' otherwise); each item is a dict with sku (non-empty str, field "
        "'items[i].sku', 'required'), qty (int >= 1, not a bool, 'items[i].qty', 'invalid') and price_cents "
        "(int >= 0, not a bool, 'items[i].price_cents', 'invalid'). coupon is optional: missing or None "
        "gives None; otherwise it must be a str that after strip and upper-casing matches 4 to 12 letters or "
        "digits, else ('coupon', 'invalid'). total_cents is the sum of qty * price_cents. If order is not a "
        "dict raise ValidationError([('order', 'invalid')]). Never modify the input."
    ),
    src_files=["src/orders.py"],
    fixture={
        "src/orders.py": '''\
from __future__ import annotations


class ValidationError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))
        self.errors = list(errors)


def validate_order(order):
    return order
''',
    },
    reference={
        "src/orders.py": '''\
from __future__ import annotations

import re


class ValidationError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors))
        self.errors = list(errors)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate_order(order):
    if not isinstance(order, dict):
        raise ValidationError([("order", "invalid")])
    errors = []
    order_id = order.get("id")
    if not isinstance(order_id, str) or not order_id.strip():
        errors.append(("id", "required" if order_id in (None, "") or (isinstance(order_id, str)) else "invalid"))
    email = order.get("email")
    clean_email = None
    if email in (None, ""):
        errors.append(("email", "required"))
    elif not isinstance(email, str):
        errors.append(("email", "invalid"))
    else:
        clean_email = email.strip().lower()
        local, _, domain = clean_email.partition("@")
        if clean_email.count("@") != 1 or not local or "." not in domain:
            errors.append(("email", "invalid"))
    items = order.get("items")
    clean_items = []
    if not isinstance(items, list) or not items:
        errors.append(("items", "required"))
    else:
        for index, item in enumerate(items):
            prefix = f"items[{index}]"
            if not isinstance(item, dict):
                errors.append((prefix, "invalid"))
                continue
            sku = item.get("sku")
            qty = item.get("qty")
            price = item.get("price_cents")
            if not isinstance(sku, str) or not sku.strip():
                errors.append((f"{prefix}.sku", "required"))
            if not _is_int(qty) or qty < 1:
                errors.append((f"{prefix}.qty", "invalid"))
            if not _is_int(price) or price < 0:
                errors.append((f"{prefix}.price_cents", "invalid"))
            clean_items.append({"sku": sku, "qty": qty, "price_cents": price})
    coupon = order.get("coupon")
    clean_coupon = None
    if coupon is not None:
        if not isinstance(coupon, str) or not re.fullmatch(r"[A-Z0-9]{4,12}", coupon.strip().upper()):
            errors.append(("coupon", "invalid"))
        else:
            clean_coupon = coupon.strip().upper()
    if errors:
        raise ValidationError(errors)
    return {
        "id": order_id.strip(),
        "email": clean_email,
        "items": clean_items,
        "coupon": clean_coupon,
        "total_cents": sum(item["qty"] * item["price_cents"] for item in clean_items),
    }
''',
    },
    tests='''\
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
''',
)

# --------------------------------------------------------------------------- 8 small feature
add(
    task_id="feature-top-words",
    category="작은 기능 추가",
    difficulty="easy",
    title="Add top_words",
    description=(
        "src/text.py has tokenize(text). Add top_words(text, n, stopwords=frozenset()) that returns the n "
        "most frequent words as a list of (word, count) tuples, sorted by count descending and then word "
        "ascending. Words come from tokenize(text), with leading and trailing apostrophes stripped and "
        "empty results dropped. Words in `stopwords` (compared case-insensitively) are excluded. If n <= 0 "
        "return []; if n is larger than the number of distinct words return all of them. Leave tokenize "
        "unchanged."
    ),
    src_files=["src/text.py"],
    fixture={
        "src/text.py": '''\
from __future__ import annotations

import re


def tokenize(text):
    return re.findall(r"[a-z']+", text.lower())
''',
    },
    reference={
        "src/text.py": '''\
from __future__ import annotations

import re
from collections import Counter


def tokenize(text):
    return re.findall(r"[a-z']+", text.lower())


def top_words(text, n, stopwords=frozenset()):
    if n <= 0:
        return []
    skip = {word.lower() for word in stopwords}
    words = [word.strip("'") for word in tokenize(text)]
    counts = Counter(word for word in words if word and word not in skip)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ordered[:n]
''',
    },
    tests='''\
import unittest

from src.text import tokenize, top_words


class TestTopWords(unittest.TestCase):
    def test_tokenize_is_unchanged(self) -> None:
        self.assertEqual(tokenize("It's A test, 2 times!"), ["it's", "a", "test", "times"])

    def test_counts_order_and_ties(self) -> None:
        text = "The cat and the hat. THE end! cat?"
        self.assertEqual(top_words(text, 3), [("the", 3), ("cat", 2), ("and", 1)])

    def test_stopwords_are_case_insensitive(self) -> None:
        text = "The cat and the hat. THE end! cat?"
        self.assertEqual(top_words(text, 2, {"THE", "And"}), [("cat", 2), ("end", 1)])
        self.assertEqual(top_words(text, 2, frozenset({"the"})), [("cat", 2), ("and", 1)])

    def test_apostrophes_are_stripped_at_the_edges(self) -> None:
        self.assertEqual(top_words("'hello' hello it's '' ' it's", 5), [("hello", 2), ("it's", 2)])

    def test_n_limits(self) -> None:
        self.assertEqual(top_words("a b", 0), [])
        self.assertEqual(top_words("a b", -3), [])
        self.assertEqual(top_words("b a a", 10), [("a", 2), ("b", 1)])
        self.assertEqual(top_words("", 3), [])


if __name__ == "__main__":
    unittest.main()
''',
)

# Run order: spread categories so an early stop still maps the most distinct skills.
ORDER = [
    "bug-window-avg",
    "parse-iso-duration",
    "rate-limiter",
    "perf-pair-count",
    "refactor-tax-discount",
    "merge-intervals",
    "validate-order",
    "feature-top-words",
]


def main() -> None:
    by_id = {str(task["id"]): task for task in TASKS}
    assert sorted(by_id) == sorted(ORDER)
    manifest = {
        "name": "roop-eval-probe",
        "description": (
            "Eight tiny, varied tasks for mapping what a worker model can and cannot do. Each task has its "
            "own starting tree (fixtures/<id>) and a hidden golden test. Reference solutions are for oracle "
            "checks only and are never given to the worker."
        ),
        "verify_default": "python3 -m unittest discover -s tests -v",
        "tasks": [by_id[name] for name in ORDER],
    }
    write(ROOT / "manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"wrote {len(TASKS)} tasks")
    for name in ORDER:
        task = by_id[name]
        print(f"  {task['difficulty']:6} {name}  [{task['category']}]")


if __name__ == "__main__":
    main()
