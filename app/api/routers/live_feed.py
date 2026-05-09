"""WebSocket endpoint for live event push."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status

from .. import deps
from ..ws.hub import get_hub

logger = logging.getLogger(__name__)
router = APIRouter(tags=["live"])


def _check_token(token: str | None) -> bool:
    if not deps.auth_enabled():
        return True
    expected = deps._API_TOKEN
    return bool(token) and token == expected


@router.websocket("/ws/events")
async def ws_events(ws: WebSocket, token: str | None = Query(default=None)):
    """Push live events to clients. Token via ?token= query param (WS can't send headers)."""
    if not _check_token(token):
        await ws.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await ws.accept()
    hub = get_hub()
    await hub.add(ws)
    try:
        # Send a hello so clients can confirm the channel is live.
        await ws.send_json({"type": "hello", "data": {"clients": hub.client_count}})
        while True:
            # We don't expect inbound messages — receive_text just keeps the
            # connection open until the client disconnects.
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.debug("WS error: %s", e)
    finally:
        await hub.remove(ws)
