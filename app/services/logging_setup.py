"""
Structured Logging Setup

Configures JSON structured logging for all BarkWatcher services.
Import and call `setup_logging()` at the start of each entry point.
"""

import logging
import sys
import time
from functools import wraps


class StructuredFormatter(logging.Formatter):
    """JSON-ish structured log formatter (no external dependency)."""

    def format(self, record):
        ts = self.formatTime(record, "%Y-%m-%dT%H:%M:%S")
        msg = record.getMessage()
        base = f'{{"ts":"{ts}","level":"{record.levelname}","logger":"{record.name}","msg":{self._escape(msg)}'
        if record.exc_info and record.exc_info[0]:
            base += f',"exc":"{self.formatException(record.exc_info)[:500]}"'
        # Attach extra fields if set via `extra=`
        for key in ("event_id", "duration_ms", "camera", "label"):
            val = getattr(record, key, None)
            if val is not None:
                base += f',"{key}":{self._escape(val)}'
        return base + "}"

    @staticmethod
    def _escape(v):
        if isinstance(v, (int, float)):
            return str(v)
        s = str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{s}"'


def setup_logging(level: int = logging.INFO):
    """Replace the root logger's handler with a structured JSON formatter."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


def timed(description: str = ""):
    """Decorator that logs execution time of a function."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            t0 = time.monotonic()
            try:
                result = fn(*args, **kwargs)
                elapsed = (time.monotonic() - t0) * 1000
                logging.getLogger(fn.__module__).info(
                    "%s completed in %.0fms",
                    description or fn.__name__,
                    elapsed,
                    extra={"duration_ms": round(elapsed)},
                )
                return result
            except Exception:
                elapsed = (time.monotonic() - t0) * 1000
                logging.getLogger(fn.__module__).warning(
                    "%s failed after %.0fms",
                    description or fn.__name__,
                    elapsed,
                    extra={"duration_ms": round(elapsed)},
                )
                raise

        return wrapper

    return decorator
