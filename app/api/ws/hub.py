"""
WebSocket hub: keeps track of all connected clients and broadcasts JSON
messages to them. Used by the MQTT bridge and the live_feed router.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class WebSocketHub:
    def __init__(self):
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def add(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.add(ws)
        logger.info("WebSocket client connected (%d total)", len(self._clients))

    async def remove(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)
        logger.info("WebSocket client disconnected (%d remaining)", len(self._clients))

    async def broadcast(self, message_type: str, data: Any) -> None:
        """Send {"type": ..., "data": ...} to every connected client."""
        if not self._clients:
            return
        payload = json.dumps({"type": message_type, "data": data}, default=str)
        async with self._lock:
            stale: list[WebSocket] = []
            for ws in self._clients:
                try:
                    await ws.send_text(payload)
                except Exception as e:
                    logger.debug("Dropping stale WS client: %s", e)
                    stale.append(ws)
            for ws in stale:
                self._clients.discard(ws)

    @property
    def client_count(self) -> int:
        return len(self._clients)


_hub: WebSocketHub | None = None


def get_hub() -> WebSocketHub:
    global _hub
    if _hub is None:
        _hub = WebSocketHub()
    return _hub
