"""
MQTT → WebSocket bridge.

Subscribes to `frigate/events` and `barkwatcher/#` and forwards selected
messages to all connected WebSocket clients via the WebSocketHub.

Runs as a background task started in the FastAPI lifespan.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Optional

import paho.mqtt.client as mqtt

from .hub import get_hub

logger = logging.getLogger(__name__)


class MQTTBridge:
    def __init__(self):
        self.host = os.getenv("FRIGATE_MQTT_HOST", "localhost")
        self.port = int(os.getenv("FRIGATE_MQTT_PORT", "1883"))
        self.username = os.getenv("MQTT_USERNAME", "")
        self.password = os.getenv("MQTT_PASSWORD", "")
        self._client: Optional[mqtt.Client] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._task: Optional[asyncio.Task] = None

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._start_with_retry()

    def _start_with_retry(self) -> None:
        import threading

        def _connect():
            max_attempts = 10
            delay = 2
            for attempt in range(1, max_attempts + 1):
                try:
                    client = mqtt.Client(client_id="barkwatcher-api-bridge", clean_session=True)
                    if self.username:
                        client.username_pw_set(self.username, self.password)
                    client.on_connect = self._on_connect
                    client.on_message = self._on_message
                    client.on_disconnect = self._on_disconnect
                    client.connect(self.host, self.port, keepalive=30)
                    client.loop_start()
                    self._client = client
                    logger.info("MQTT bridge connected to %s:%d", self.host, self.port)
                    return
                except Exception as e:
                    logger.warning(
                        "MQTT bridge connect attempt %d/%d failed: %s",
                        attempt,
                        max_attempts,
                        e,
                    )
                    import time

                    time.sleep(min(delay * attempt, 30))
            logger.error("MQTT bridge gave up after %d attempts — live events disabled", max_attempts)

        threading.Thread(target=_connect, daemon=True).start()

    def stop(self) -> None:
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
            logger.info("MQTT bridge stopped")

    # ── MQTT callbacks ────────────────────────────────────────────

    def _on_disconnect(self, client, userdata, rc):
        if rc != 0:
            logger.warning("MQTT bridge disconnected unexpectedly (rc=%s), paho will auto-reconnect", rc)

    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            client.subscribe("frigate/events", qos=0)
            client.subscribe("barkwatcher/#", qos=0)
            logger.info("MQTT bridge subscribed to frigate/events + barkwatcher/#")
        else:
            logger.warning("MQTT bridge connect rc=%s", rc)

    def _on_message(self, client, userdata, msg):
        # Runs on the paho thread; bounce into the asyncio loop.
        try:
            payload_text = msg.payload.decode("utf-8", errors="replace")
        except Exception:
            return
        try:
            payload = json.loads(payload_text)
        except Exception:
            payload = {"raw": payload_text}

        topic = msg.topic
        if topic == "frigate/events":
            event_type = payload.get("type")
            after = payload.get("after") or {}
            if event_type == "end":
                self._dispatch(
                    "event.frigate",
                    {
                        "frigate_id": after.get("id"),
                        "label": after.get("label"),
                        "camera": after.get("camera"),
                        "score": after.get("score"),
                        "start_time": after.get("start_time"),
                        "end_time": after.get("end_time"),
                    },
                )
        elif topic.startswith("barkwatcher/"):
            self._dispatch(f"barkwatcher.{topic.split('/', 1)[1]}", payload)

    def _dispatch(self, message_type: str, data) -> None:
        if self._loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(
                get_hub().broadcast(message_type, data),
                self._loop,
            )
        except Exception as e:
            logger.debug("WS dispatch failed: %s", e)


_bridge: Optional[MQTTBridge] = None


def get_bridge() -> MQTTBridge:
    global _bridge
    if _bridge is None:
        _bridge = MQTTBridge()
    return _bridge
