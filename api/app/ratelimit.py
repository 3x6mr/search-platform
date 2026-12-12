"""Per-user rate limits (token buckets, in memory).

One API instance keeps its own buckets; with several instances, move the buckets to
Redis or rely on edge rules. Limits are generous for people and tight for scripts.
"""

import math
import threading
import time
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status

from app.auth import CurrentUser, get_current_user


class TokenBucket:
    def __init__(
        self, capacity: int, refill_per_s: float, clock: Callable[[], float] = time.monotonic
    ):
        self.capacity = capacity
        self.refill = refill_per_s
        self.clock = clock
        self._state: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def take(self, key: str) -> float:
        """Consume one token; returns 0 when allowed, else seconds until the next token."""
        with self._lock:
            now = self.clock()
            tokens, last = self._state.get(key, (float(self.capacity), now))
            tokens = min(self.capacity, tokens + (now - last) * self.refill)
            if tokens >= 1:
                self._state[key] = (tokens - 1, now)
                if len(self._state) > 50_000:  # drop idle keys
                    self._state = {k: v for k, v in self._state.items() if now - v[1] < 3600}
                return 0.0
            self._state[key] = (tokens, now)
            return (1 - tokens) / self.refill


# Search-as-you-type: bursts of 30, then 2 per second sustained.
SEARCH = TokenBucket(capacity=30, refill_per_s=2)
# Uploads: bursts of 30 files, then one every 2 seconds.
UPLOADS = TokenBucket(capacity=30, refill_per_s=0.5)


def limit(bucket: TokenBucket):
    def dependency(user: Annotated[CurrentUser, Depends(get_current_user)]) -> None:
        wait = bucket.take(str(user.id))
        if wait:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many requests. Please wait a moment and try again.",
                headers={"Retry-After": str(math.ceil(wait))},
            )

    return Depends(dependency)
