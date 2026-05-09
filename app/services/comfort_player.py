"""
Comfort player client for BarkWatcher.

Publishes a small JSON message to an MQTT topic whenever the system wants to
play a soothing sound (e.g. when the puppy is whining). A separate host-side
process (`scripts/comfort_player_host.py`) subscribes to the same topic and
performs the actual playback on a Bluetooth speaker paired with the host.

This split exists because routing audio to a Bluetooth sink from inside a
Docker container is fragile — BlueZ / PulseAudio live on the host and the
cleanest boundary is an MQTT message.

Environment variables:
    COMFORT_MQTT_HOST       default: localhost (overridden to 'mqtt' in Docker)
    COMFORT_MQTT_PORT       default: 1883
    COMFORT_MQTT_TOPIC      default: barkwatcher/comfort/play
    COMFORT_ENABLED         default: true
    COMFORT_COOLDOWN        default: 60  (seconds between plays, across all sounds)
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class PlayRequest:
    sound: str  # filename or logical name ("calm_voice", "white_noise")
    volume: float = 0.6  # 0.0 – 1.0
    loop: int = 1  # play N times
    reason: str = ""  # free-form context for logs/UI
    ts: float = 0.0  # epoch seconds, filled in by client


class ComfortPlayerClient:
    """MQTT-only publisher. Does not play audio itself."""

    def __init__(self):
        self.enabled = os.getenv("COMFORT_ENABLED", "true").lower() == "true"
        self.host = os.getenv("COMFORT_MQTT_HOST", "localhost")
        self.port = int(os.getenv("COMFORT_MQTT_PORT", "1883"))
        self.topic = os.getenv("COMFORT_MQTT_TOPIC", "barkwatcher/comfort/play")
        self.cooldown = float(os.getenv("COMFORT_COOLDOWN", "60"))
        # Initialize so the first call is always allowed (cooldown gate uses
        # `now - _last_play < cooldown`; with _last_play = 0.0, the first
        # call would be blocked when uptime < cooldown).
        self._last_play = -self.cooldown
        self._lock = threading.Lock()
        self._client = None

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import paho.mqtt.client as mqtt

            c = mqtt.Client(client_id="barkwatcher-comfort-pub", clean_session=True)
            c.connect(self.host, self.port, keepalive=30)
            c.loop_start()
            self._client = c
            return c
        except Exception as e:
            logger.warning("Comfort MQTT connect failed: %s", e)
            return None

    def play(self, sound: str, *, reason: str = "", volume: float = 0.6, loop: int = 1) -> bool:
        if not self.enabled:
            return False

        now = time.monotonic()
        with self._lock:
            if now - self._last_play < self.cooldown:
                logger.debug(
                    "Comfort play suppressed by cooldown (%.0fs remaining)",
                    self.cooldown - (now - self._last_play),
                )
                return False
            self._last_play = now

        client = self._get_client()
        if client is None:
            return False

        req = PlayRequest(sound=sound, volume=volume, loop=loop, reason=reason, ts=time.time())
        payload = json.dumps(asdict(req))
        try:
            client.publish(self.topic, payload, qos=1, retain=False)
            logger.info("Comfort play queued: sound=%s reason=%s", sound, reason)
            return True
        except Exception as e:
            logger.warning("Comfort MQTT publish failed: %s", e)
            return False


_client: Optional[ComfortPlayerClient] = None


def get_comfort_player() -> ComfortPlayerClient:
    global _client
    if _client is None:
        _client = ComfortPlayerClient()
    return _client


def play_comfort_sound(sound: str = "calm_voice", reason: str = "", volume: float = 0.6, loop: int = 1) -> bool:
    """Convenience wrapper."""
    return get_comfort_player().play(sound, reason=reason, volume=volume, loop=loop)
