"""In-memory sliding window limits.

Counts live in this process: they reset on restart, and each worker keeps its
own. Several servers or workers would need a shared store.
"""

import math
import time
from collections import deque
from threading import Lock

WINDOW_SECONDS = 60
# Beyond this many keys, forget those with no recent events.
MAX_KEYS = 10_000


def now() -> float:
    """Monotonic seconds. Tests replace this to move time."""
    return time.monotonic()


class SlidingWindow:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = Lock()

    def _recent(self, key: str, current: float) -> deque[float]:
        events = self._events.get(key, deque())
        while events and events[0] <= current - WINDOW_SECONDS:
            events.popleft()
        return events

    def _wait(self, events: deque[float], limit: int, current: float) -> int:
        """Seconds until another event fits, or 0 if one fits now."""
        if len(events) < limit:
            return 0
        return max(1, math.ceil(events[0] + WINDOW_SECONDS - current))

    def wait(self, key: str, limit: int) -> int:
        """Check without counting."""
        with self._lock:
            current = now()
            return self._wait(self._recent(key, current), limit, current)

    def hit(self, key: str, limit: int) -> int:
        """Count one event if it fits. Refused events are not counted."""
        with self._lock:
            current = now()
            events = self._recent(key, current)
            wait = self._wait(events, limit, current)

            if not wait:
                events.append(current)
                self._events[key] = events

                if len(self._events) > MAX_KEYS:
                    self._forget_idle(current)

            return wait

    def _forget_idle(self, current: float) -> None:
        for key in list(self._events):
            if not self._recent(key, current):
                del self._events[key]

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


limiter = SlidingWindow()
