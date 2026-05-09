"""Tests for the sustained behavior tracker."""

from datetime import datetime, timedelta

from app.services.behavior_tracker import BehaviorTracker, SustainedRule


def _make_tracker(**overrides):
    defaults = dict(
        event_type="bark",
        window_seconds=300,
        min_count=6,
        priority="warning",
        cooldown_seconds=300,
    )
    defaults.update(overrides)
    return BehaviorTracker(rules=[SustainedRule(**defaults)])


def test_no_alert_below_threshold():
    tracker = _make_tracker(min_count=6)
    base = datetime(2026, 4, 12, 10, 0, 0)
    for i in range(5):
        result = tracker.record("bark", base + timedelta(seconds=i * 10))
    assert result is None


def test_alert_fires_at_threshold():
    tracker = _make_tracker(min_count=6, window_seconds=300)
    base = datetime(2026, 4, 12, 10, 0, 0)
    for i in range(5):
        result = tracker.record("bark", base + timedelta(seconds=i * 30))
        assert result is None
    # 6th detection should fire
    result = tracker.record("bark", base + timedelta(seconds=150))
    assert result is not None
    assert result["event_type"] == "bark"
    assert result["count"] == 6
    assert "Sustained barking" in result["message"]
    assert result["priority"] == "warning"


def test_old_detections_pruned():
    tracker = _make_tracker(min_count=3, window_seconds=60)
    base = datetime(2026, 4, 12, 10, 0, 0)
    # 2 detections at t=0, t=10
    tracker.record("bark", base)
    tracker.record("bark", base + timedelta(seconds=10))
    # Jump to t=120 — first two should be pruned from the 60s window
    tracker.record("bark", base + timedelta(seconds=120))
    tracker.record("bark", base + timedelta(seconds=130))
    result = tracker.record("bark", base + timedelta(seconds=140))
    assert result is not None
    # Only the last 3 detections should be in the window
    assert result["count"] == 3


def test_cooldown_prevents_refire():
    tracker = _make_tracker(min_count=3, window_seconds=300, cooldown_seconds=300)
    base = datetime(2026, 4, 12, 10, 0, 0)
    # Fire first sustained alert
    for i in range(3):
        tracker.record("bark", base + timedelta(seconds=i * 10))
    # Next detections within cooldown should not fire again
    for i in range(3, 10):
        result = tracker.record("bark", base + timedelta(seconds=i * 10))
        assert result is None


def test_cooldown_expires():
    tracker = _make_tracker(min_count=3, window_seconds=600, cooldown_seconds=60)
    base = datetime(2026, 4, 12, 10, 0, 0)
    # Fire first
    tracker.record("bark", base)
    tracker.record("bark", base + timedelta(seconds=10))
    first = tracker.record("bark", base + timedelta(seconds=20))
    assert first is not None
    # Detection within cooldown — should not fire
    result = tracker.record("bark", base + timedelta(seconds=50))
    assert result is None
    # Detection after cooldown expires (>60s from first alert at t=20)
    second = tracker.record("bark", base + timedelta(seconds=90))
    assert second is not None


def test_untracked_event_type_returns_none():
    tracker = _make_tracker(event_type="bark")
    result = tracker.record("whine", datetime(2026, 4, 12, 10, 0, 0))
    assert result is None


def test_reset_clears_state():
    tracker = _make_tracker(min_count=3, window_seconds=300)
    base = datetime(2026, 4, 12, 10, 0, 0)
    tracker.record("bark", base)
    tracker.record("bark", base + timedelta(seconds=10))
    tracker.reset("bark")
    # After reset, need 3 fresh detections — only add 2
    tracker.record("bark", base + timedelta(seconds=20))
    result = tracker.record("bark", base + timedelta(seconds=30))
    assert result is None  # only 2 after reset (need 3)


def test_actual_duration_in_result():
    tracker = _make_tracker(min_count=3, window_seconds=300)
    base = datetime(2026, 4, 12, 10, 0, 0)
    tracker.record("bark", base)
    tracker.record("bark", base + timedelta(seconds=60))
    result = tracker.record("bark", base + timedelta(seconds=120))
    assert result is not None
    assert result["actual_duration_seconds"] == 120.0
