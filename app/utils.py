"""
Shared utilities for BarkWatcher entry-point services.
"""

import logging
import signal
import threading
import time

logger = logging.getLogger(__name__)


def setup_signal_handlers(shutdown_fn):
    """Register SIGTERM/SIGINT to log and call shutdown_fn."""

    def _handler(sig, frame):
        logger.info("Shutdown signal received.")
        shutdown_fn()

    signal.signal(signal.SIGTERM, _handler)
    signal.signal(signal.SIGINT, _handler)


def retry(func, *, max_retries: int = 3, base_delay: float = 1.0, description: str = ""):
    """Retry func() with exponential backoff. Raises last exception on exhaustion."""
    last_err = None
    for attempt in range(max_retries):
        try:
            return func()
        except Exception as e:
            last_err = e
            delay = base_delay * (2**attempt)
            logger.warning(
                "%s failed (attempt %d/%d): %s — retrying in %.1fs",
                description,
                attempt + 1,
                max_retries,
                e,
                delay,
            )
            time.sleep(delay)
    raise last_err  # type: ignore[misc]


class TTLSet:
    """Thread-safe set that auto-expires entries after `ttl` seconds."""

    def __init__(self, ttl: float = 300):
        self._ttl = ttl
        self._data: dict[str, float] = {}
        self._lock = threading.Lock()

    def add(self, key: str) -> bool:
        """Add key. Returns True if key was NEW, False if already present."""
        now = time.monotonic()
        with self._lock:
            self._evict(now)
            if key in self._data:
                return False
            self._data[key] = now
            return True

    def _evict(self, now: float):
        cutoff = now - self._ttl
        self._data = {k: v for k, v in self._data.items() if v > cutoff}
