"""Tests for the comfort player MQTT client."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))

from services.comfort_player import ComfortPlayerClient  # noqa: E402


def _make(env: dict) -> ComfortPlayerClient:
    with patch.dict("os.environ", env, clear=False):
        return ComfortPlayerClient()


def test_disabled_short_circuits():
    c = _make({"COMFORT_ENABLED": "false"})
    assert c.play("calm_voice") is False


def test_publish_emits_mqtt_message():
    c = _make({"COMFORT_ENABLED": "true", "COMFORT_COOLDOWN": "0"})
    fake = MagicMock()
    c._client = fake
    ok = c.play("calm_voice", reason="whine", volume=0.5, loop=2)
    assert ok is True
    assert fake.publish.called
    topic, payload = fake.publish.call_args[0][0], fake.publish.call_args[0][1]
    assert topic == "barkwatcher/comfort/play"
    import json

    data = json.loads(payload)
    assert data["sound"] == "calm_voice"
    assert data["reason"] == "whine"
    assert data["volume"] == 0.5
    assert data["loop"] == 2


def test_cooldown_blocks_rapid_second_play():
    c = _make({"COMFORT_ENABLED": "true", "COMFORT_COOLDOWN": "60"})
    c._client = MagicMock()
    assert c.play("a") is True
    assert c.play("b") is False


def test_mqtt_failure_returns_false():
    c = _make({"COMFORT_ENABLED": "true", "COMFORT_COOLDOWN": "0"})
    fake = MagicMock()
    fake.publish.side_effect = RuntimeError("mqtt down")
    c._client = fake
    assert c.play("a") is False
