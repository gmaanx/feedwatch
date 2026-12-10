import time
from collections import deque
from threading import Lock


class SlidingWindowRateLimiter:
    """In-memory bounded sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: int = 60, max_keys: int = 10000) -> None:
        self.max_requests = max(1, max_requests)
        self.window_seconds = max(1, window_seconds)
        self.max_keys = max_keys
        self._buckets: dict[str, deque[float]] = {}
        self._lock = Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            if len(self._buckets) >= self.max_keys and key not in self._buckets:
                # Evict stale buckets to keep memory bounded
                stale_keys = [
                    k for k, q in self._buckets.items() if not q or q[-1] < cutoff
                ]
                for k in stale_keys:
                    del self._buckets[k]
                if len(self._buckets) >= self.max_keys:
                    oldest_key = next(iter(self._buckets))
                    del self._buckets[oldest_key]

            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])) + 1)
                return False, retry_after

            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
