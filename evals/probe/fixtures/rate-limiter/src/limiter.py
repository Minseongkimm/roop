from __future__ import annotations


class SlidingWindowLimiter:
    def __init__(self, limit, window_seconds, clock):
        raise NotImplementedError

    def allow(self, key):
        raise NotImplementedError

    def retry_after(self, key):
        raise NotImplementedError
