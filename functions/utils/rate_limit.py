"""In-memory sliding-window rate limiter (suitable for single-instance Cloud Functions)."""

import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """Tracks per-key and global attempt timestamps over a sliding time window."""

    def __init__(self, *, window_seconds: int, max_per_key: int, max_total: int):
        self.window_seconds = window_seconds
        self.max_per_key = max_per_key
        self.max_total = max_total
        self._by_key: dict[str, deque[float]] = defaultdict(deque)
        self._all: deque[float] = deque()

    def allow(self, key: str, now: float | None = None) -> bool:
        """Records an attempt and returns True if within limits, or False if rate-limited."""
        current = time.time() if now is None else now
        cutoff = current - self.window_seconds

        key_attempts = self._by_key[key]
        for bucket in (key_attempts, self._all):
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

        if len(key_attempts) >= self.max_per_key or len(self._all) >= self.max_total:
            return False

        key_attempts.append(current)
        self._all.append(current)
        return True

    def reset(self) -> None:
        """Clears all tracked attempt history (useful in unit tests)."""
        self._by_key.clear()
        self._all.clear()
