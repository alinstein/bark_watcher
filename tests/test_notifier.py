"""Tests for the notifier service."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))

from services.notifier import Notification, Notifier  # noqa: E402


def _make(env: dict) -> Notifier:
    with patch.dict("os.environ", env, clear=False):
        return Notifier()


def _notify(n: Notifier, **kw) -> bool:
    return n.send(Notification(**kw))


def test_priority_gating_blocks_below_threshold():
    n = _make({"NOTIFY_BACKEND": "log", "NOTIFY_MIN_PRIORITY": "warning", "NOTIFY_COOLDOWN_SECONDS": "0"})
    assert _notify(n, title="t", message="m", priority="info") is False
    assert _notify(n, title="t2", message="m", priority="warning") is True


def test_none_backend_short_circuits():
    n = _make({"NOTIFY_BACKEND": "none"})
    assert _notify(n, title="t", message="m", priority="critical") is False


def test_cooldown_suppresses_duplicate():
    n = _make({"NOTIFY_BACKEND": "log", "NOTIFY_COOLDOWN_SECONDS": "60", "NOTIFY_MIN_PRIORITY": "info"})
    assert _notify(n, title="dup", message="m1") is True
    assert _notify(n, title="dup", message="m2") is False


def test_ntfy_backend_posts_to_topic():
    n = _make(
        {
            "NOTIFY_BACKEND": "ntfy",
            "NOTIFY_NTFY_TOPIC": "bw-test",
            "NOTIFY_NTFY_SERVER": "https://ntfy.sh",
            "NOTIFY_MIN_PRIORITY": "info",
            "NOTIFY_COOLDOWN_SECONDS": "0",
        }
    )
    with patch("services.notifier.requests.post") as post:
        post.return_value = MagicMock(status_code=200, raise_for_status=lambda: None)
        ok = _notify(n, title="Bark", message="Loud", priority="warning", tags=["bark"])
    assert ok is True
    assert post.called
    args, kwargs = post.call_args
    assert "bw-test" in args[0]
    assert kwargs["headers"]["Title"] == "Bark"
    assert kwargs["headers"]["Priority"] == "high"
    assert kwargs["headers"]["Tags"] == "bark"


def test_webhook_backend_posts_json():
    n = _make(
        {
            "NOTIFY_BACKEND": "webhook",
            "NOTIFY_WEBHOOK_URL": "https://hooks.example.com/xyz",
            "NOTIFY_MIN_PRIORITY": "info",
            "NOTIFY_COOLDOWN_SECONDS": "0",
        }
    )
    with patch("services.notifier.requests.post") as post:
        post.return_value = MagicMock(status_code=200, raise_for_status=lambda: None)
        ok = _notify(n, title="Alert", message="Body", priority="critical")
    assert ok is True
    assert post.called
    args, kwargs = post.call_args
    assert args[0] == "https://hooks.example.com/xyz"
    payload = kwargs["json"]
    assert payload["title"] == "Alert"
    assert payload["priority"] == "critical"
    assert "*Alert*" in payload["text"]


def test_missing_ntfy_topic_fails_gracefully():
    n = _make(
        {
            "NOTIFY_BACKEND": "ntfy",
            "NOTIFY_NTFY_TOPIC": "",
            "NOTIFY_MIN_PRIORITY": "info",
            "NOTIFY_COOLDOWN_SECONDS": "0",
        }
    )
    assert _notify(n, title="t", message="m", priority="warning") is False
