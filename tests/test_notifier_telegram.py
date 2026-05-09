"""Tests for the Telegram notifier backend."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))

from services.notifier import Notification, Notifier


def _make(env: dict) -> Notifier:
    with patch.dict("os.environ", env, clear=False):
        return Notifier()


def _notify(n: Notifier, **kw) -> bool:
    return n.send(Notification(**kw))


_BASE_ENV = {
    "NOTIFY_BACKEND": "telegram",
    "TELEGRAM_BOT_TOKEN": "123:ABC",
    "TELEGRAM_CHAT_ID": "-1001234567890",
    "NOTIFY_MIN_PRIORITY": "info",
    "NOTIFY_COOLDOWN_SECONDS": "0",
}


def test_telegram_posts_to_correct_url():
    n = _make(_BASE_ENV)
    with patch("services.notifier.requests.post") as mock_post:
        mock_post.return_value = MagicMock(raise_for_status=lambda: None)
        ok = _notify(n, title="Puppy alert", message="She is barking!", priority="critical")
    assert ok is True
    url = mock_post.call_args[0][0]
    assert "123:ABC" in url
    assert "sendMessage" in url


def test_telegram_sends_correct_payload():
    n = _make(_BASE_ENV)
    with patch("services.notifier.requests.post") as mock_post:
        mock_post.return_value = MagicMock(raise_for_status=lambda: None)
        _notify(n, title="Alert Title", message="Alert body", priority="warning")
    payload = mock_post.call_args[1]["json"]
    assert payload["chat_id"] == "-1001234567890"
    assert "*Alert Title*" in payload["text"]
    assert "Alert body" in payload["text"]
    assert payload["parse_mode"] == "Markdown"


def test_telegram_uses_5s_timeout():
    n = _make(_BASE_ENV)
    with patch("services.notifier.requests.post") as mock_post:
        mock_post.return_value = MagicMock(raise_for_status=lambda: None)
        _notify(n, title="t", message="m", priority="info")
    assert mock_post.call_args[1]["timeout"] == 5


def test_missing_bot_token_fails_gracefully():
    env = {**_BASE_ENV, "TELEGRAM_BOT_TOKEN": ""}
    n = _make(env)
    # Should return False without raising.
    ok = _notify(n, title="t", message="m", priority="critical")
    assert ok is False


def test_missing_chat_id_fails_gracefully():
    env = {**_BASE_ENV, "TELEGRAM_CHAT_ID": ""}
    n = _make(env)
    ok = _notify(n, title="t", message="m", priority="critical")
    assert ok is False


def test_http_error_is_swallowed():
    n = _make(_BASE_ENV)
    with patch("services.notifier.requests.post") as mock_post:
        mock_post.return_value = MagicMock(raise_for_status=MagicMock(side_effect=Exception("HTTP 429")))
        ok = _notify(n, title="t", message="m", priority="warning")
    assert ok is False
