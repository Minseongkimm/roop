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
