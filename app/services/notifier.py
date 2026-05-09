"""
Notifications service for BarkWatcher.

Supports multiple backends:
  - ntfy:     POST to ntfy.sh (or self-hosted) topic
  - webhook:  Generic JSON POST to any HTTP endpoint (Slack/Discord compatible)
  - telegram: POST to Telegram Bot API
  - log:      Logs only (default fallback)

Configured via env vars so the service can run without touching config.yaml:
  NOTIFY_BACKEND       = "ntfy" | "webhook" | "telegram" | "log" | "none"
  NOTIFY_NTFY_TOPIC    = e.g. "barkwatcher-alerts"
  NOTIFY_NTFY_SERVER   = default "https://ntfy.sh"
  NOTIFY_WEBHOOK_URL   = full URL for generic webhooks
  TELEGRAM_BOT_TOKEN   = Bot token from @BotFather
  TELEGRAM_CHAT_ID     = Target chat / group ID
  NOTIFY_MIN_PRIORITY  = "info" | "warning" | "critical" (default info)
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Optional

import requests

logger = logging.getLogger(__name__)

_PRIORITY_RANK = {"info": 0, "warning": 1, "critical": 2}

_NTFY_PRIORITY = {"info": "default", "warning": "high", "critical": "urgent"}


@dataclass
class Notification:
    title: str
    message: str
    priority: str = "info"  # info | warning | critical
    tags: Optional[list[str]] = None  # e.g. ["bark", "camera:front"]
    url: Optional[str] = None  # click-through link


class Notifier:
    """Thread-safe notification dispatcher with cooldown + priority gating."""

    def __init__(self):
        self.backend = os.getenv("NOTIFY_BACKEND", "log").lower()
        self.min_priority = os.getenv("NOTIFY_MIN_PRIORITY", "info").lower()
        self.ntfy_topic = os.getenv("NOTIFY_NTFY_TOPIC", "")
        self.ntfy_server = os.getenv("NOTIFY_NTFY_SERVER", "https://ntfy.sh").rstrip("/")
        self.webhook_url = os.getenv("NOTIFY_WEBHOOK_URL", "")
        self.telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        self.telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
        self.cooldown_seconds = float(os.getenv("NOTIFY_COOLDOWN_SECONDS", "30"))
        self._last_sent: dict[str, float] = {}
        self._lock = threading.Lock()

    def _meets_priority(self, priority: str) -> bool:
        return _PRIORITY_RANK.get(priority, 0) >= _PRIORITY_RANK.get(self.min_priority, 0)

    def _cooldown_ok(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            last = self._last_sent.get(key, 0)
            if now - last < self.cooldown_seconds:
                return False
            self._last_sent[key] = now
            return True

    def send(self, n: Notification) -> bool:
        if self.backend == "none":
            return False
        if not self._meets_priority(n.priority):
            logger.debug("Notification below threshold: %s", n.title)
            return False

        dedup_key = f"{n.title}:{n.priority}"
        if not self._cooldown_ok(dedup_key):
            logger.debug("Notification suppressed by cooldown: %s", dedup_key)
            return False

        try:
            if self.backend == "ntfy":
                return self._send_ntfy(n)
            if self.backend == "webhook":
                return self._send_webhook(n)
            if self.backend == "telegram":
                return self._send_telegram(n)
            logger.info("[notify/%s] %s — %s", n.priority, n.title, n.message)
            return True
        except Exception as e:
            logger.warning("Notification failed (%s): %s", self.backend, e)
            return False

    def _send_ntfy(self, n: Notification) -> bool:
        if not self.ntfy_topic:
            logger.warning("ntfy backend selected but NOTIFY_NTFY_TOPIC not set")
            return False
        headers = {
            "Title": n.title,
            "Priority": _NTFY_PRIORITY.get(n.priority, "default"),
        }
        if n.tags:
            headers["Tags"] = ",".join(n.tags)
        if n.url:
            headers["Click"] = n.url
        r = requests.post(
            f"{self.ntfy_server}/{self.ntfy_topic}",
            data=n.message.encode("utf-8"),
            headers=headers,
            timeout=5,
        )
        r.raise_for_status()
        return True

    def _send_telegram(self, n: Notification) -> bool:
        if not self.telegram_bot_token or not self.telegram_chat_id:
            logger.warning("telegram backend selected but TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set")  # noqa: E501
            return False
        url = f"https://api.telegram.org/bot{self.telegram_bot_token}/sendMessage"
        text = f"*{n.title}*\n{n.message}"
        r = requests.post(
            url,
            json={"chat_id": self.telegram_chat_id, "text": text, "parse_mode": "Markdown"},
            timeout=5,
        )
        r.raise_for_status()
        return True

    def _send_webhook(self, n: Notification) -> bool:
        if not self.webhook_url:
            logger.warning("webhook backend selected but NOTIFY_WEBHOOK_URL not set")
            return False
        payload = {
            "title": n.title,
            "message": n.message,
            "priority": n.priority,
            "tags": n.tags or [],
            "url": n.url,
            # Also include Slack/Discord-friendly `text` field
            "text": f"*{n.title}*\n{n.message}",
        }
        r = requests.post(self.webhook_url, json=payload, timeout=5)
        r.raise_for_status()
        return True


_notifier: Optional[Notifier] = None


def get_notifier() -> Notifier:
    global _notifier
    if _notifier is None:
        _notifier = Notifier()
    return _notifier


def notify(
    title: str,
    message: str,
    priority: str = "info",
    tags: Optional[list[str]] = None,
    url: Optional[str] = None,
) -> bool:
    """Convenience wrapper."""
    return get_notifier().send(Notification(title=title, message=message, priority=priority, tags=tags, url=url))
