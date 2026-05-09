"""Tests for the WebSocket live feed endpoint."""

import importlib
from unittest.mock import patch

from fastapi.testclient import TestClient


def _build_client(env: dict | None = None) -> TestClient:
    with patch.dict("os.environ", env or {}, clear=False):
        from app.api import deps as deps_mod

        importlib.reload(deps_mod)
        from app.api import main as main_mod

        importlib.reload(main_mod)
        # Don't actually start the MQTT bridge in tests.
        with (
            patch("app.api.ws.mqtt_bridge.MQTTBridge.start", return_value=None),
            patch("app.api.ws.mqtt_bridge.MQTTBridge.stop", return_value=None),
        ):
            return TestClient(main_mod.app)


def test_ws_hello_message():
    client = _build_client({"BARKWATCHER_API_TOKEN": ""})
    with client.websocket_connect("/api/v1/ws/events") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "hello"
        assert "clients" in msg["data"]


def test_ws_rejects_missing_token_when_auth_enabled():
    client = _build_client({"BARKWATCHER_API_TOKEN": "secret"})
    import pytest
    from fastapi.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/ws/events") as ws:
            ws.receive_text()


def test_ws_accepts_valid_token():
    client = _build_client({"BARKWATCHER_API_TOKEN": "secret"})
    with client.websocket_connect("/api/v1/ws/events?token=secret") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "hello"


def test_hub_broadcast():
    """Hub should fan messages to connected clients."""
    import asyncio

    from app.api.ws.hub import WebSocketHub

    hub = WebSocketHub()

    class FakeWS:
        def __init__(self):
            self.sent = []

        async def send_text(self, msg):
            self.sent.append(msg)

    a, b = FakeWS(), FakeWS()

    async def run():
        await hub.add(a)
        await hub.add(b)
        await hub.broadcast("event.test", {"x": 1})

    asyncio.run(run())
    assert any('"event.test"' in m for m in a.sent)
    assert any('"event.test"' in m for m in b.sent)
