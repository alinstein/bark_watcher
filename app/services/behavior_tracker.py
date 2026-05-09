"""
Sustained Behavior Tracker

Tracks a sliding window of recent detections per event type (bark, whine, howl)
and fires "sustained" alerts when detections accumulate past a threshold within
a configurable time window.

Example: if 6+ bark detections occur within a 5-minute window, fire a
"sustained barking" alert with the actual measured duration.
"""

import logging
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)


@dataclass
class SustainedRule:
    """When to fire a sustained-behavior alert."""

    event_type: str  # bark, whine, howl
    window_seconds: float = 300  # look-back window (default 5 min)
    min_count: int = 6  # detections needed within the window
    priority: str = "warning"
    cooldown_seconds: float = 300  # don't re-fire within this period


@dataclass
class _Window:
    """Sliding window of detection timestamps for one event type."""

    timestamps: list[datetime] = field(default_factory=list)
    last_alert_time: datetime | None = None


class BehaviorTracker:
    """
    Accumulates individual detection events and decides when a behaviour
    has been sustained long enough to warrant a higher-priority alert.

    Thread-safe — called from the audio classifier callback which may run
    on a different thread than the main loop.
    """

    def __init__(self, rules: list[SustainedRule] | None = None):
        self._rules: dict[str, SustainedRule] = {}
        self._windows: dict[str, _Window] = defaultdict(_Window)
        self._lock = threading.Lock()

        for rule in rules or []:
            self._rules[rule.event_type] = rule

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def record(self, event_type: str, timestamp: datetime | None = None) -> dict | None:
        """
        Record a detection and check whether sustained behaviour should fire.

        Returns a dict describing the sustained alert if one should fire,
        or None if no sustained threshold was crossed.

        Returned dict shape::

            {
                "event_type": "bark",
                "count": 8,
                "window_seconds": 300,
                "actual_duration_seconds": 247.3,
                "priority": "warning",
                "message": "Sustained barking for ~4 minutes (8 detections in 5m window)",
            }
        """
        ts = timestamp or datetime.now()
        rule = self._rules.get(event_type)
        if rule is None:
            return None

        with self._lock:
            win = self._windows[event_type]
            win.timestamps.append(ts)

            # Prune timestamps outside the window
            cutoff = ts - timedelta(seconds=rule.window_seconds)
            win.timestamps = [t for t in win.timestamps if t >= cutoff]

            # Check if we have enough detections
            if len(win.timestamps) < rule.min_count:
                return None

            # Check cooldown — don't re-fire too frequently
            if win.last_alert_time is not None:
                since_last = (ts - win.last_alert_time).total_seconds()
                if since_last < rule.cooldown_seconds:
                    return None

            # We're firing!  Compute actual duration from earliest to latest.
            earliest = min(win.timestamps)
            duration_secs = (ts - earliest).total_seconds()
            duration_mins = max(1, round(duration_secs / 60))

            win.last_alert_time = ts

            return {
                "event_type": event_type,
                "count": len(win.timestamps),
                "window_seconds": rule.window_seconds,
                "actual_duration_seconds": round(duration_secs, 1),
                "priority": rule.priority,
                "message": (
                    f"Sustained {event_type}ing for ~{duration_mins} "
                    f"minute{'s' if duration_mins != 1 else ''} "
                    f"({len(win.timestamps)} detections in "
                    f"{round(rule.window_seconds / 60)}m window)"
                ),
            }

    def reset(self, event_type: str | None = None):
        """Clear tracking state.  If event_type is None, clear everything."""
        with self._lock:
            if event_type is None:
                self._windows.clear()
            else:
                self._windows.pop(event_type, None)
