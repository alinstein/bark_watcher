"""Tests for _AudioHandler integrated into FrigateEventListener."""

import json
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))


def _make_handler():
    """Build an _AudioHandler with all external deps mocked."""
    from config import AudioConfig, CalmingAgentConfig, Config

    cfg = Config()
    cfg.audio = AudioConfig(
        mqtt_events_topic="barkwatcher/audio/events",
        mqtt_qos=1,
    )
    cfg.calming_agent = CalmingAgentConfig(trigger_topic="barkwatcher/calming/trigger")

    mock_db = MagicMock()
    mock_db.insert_event.return_value = "evt-uuid"

    mock_emb = MagicMock()
    mock_emb.embed_text.return_value = [0.0] * 384

    fake_client = MagicMock()

    with patch("services.mqtt_listener.get_config", return_value=cfg):
        from services.mqtt_listener import _AudioHandler

        handler = _AudioHandler(mock_db, mock_emb, fake_client)

    return handler, mock_db, mock_emb, fake_client


def test_bark_event_writes_to_db():
    handler, db, emb, client = _make_handler()
    handler.handle({"event_type": "bark", "label": "Bark", "confidence": 0.88, "ts": time.time()})
    assert db.insert_event.called
    kw = db.insert_event.call_args[1]
    assert kw["event_type"] == "bark"
    assert kw["confidence"] == 0.88


def test_embedding_is_generated_and_stored():
    handler, db, emb, client = _make_handler()
    handler.handle({"event_type": "whine", "label": "Whimper", "confidence": 0.6, "ts": time.time()})
    assert emb.embed_text.called
    kw = db.insert_event.call_args[1]
    assert kw["embedding"] is not None


def test_cooldown_drops_rapid_duplicate():
    handler, db, emb, client = _make_handler()
    ts = time.time()
    handler.handle({"event_type": "bark", "label": "Bark", "confidence": 0.8, "ts": ts})
    handler.handle({"event_type": "bark", "label": "Bark", "confidence": 0.9, "ts": ts + 2})
    assert db.insert_event.call_count == 1


def test_sustained_publishes_calming_trigger():
    handler, db, emb, client = _make_handler()
    handler.tracker.record = MagicMock(
        return_value={
            "event_type": "bark",
            "count": 8,
            "window_seconds": 300,
            "actual_duration_seconds": 240.0,
            "priority": "warning",
            "message": "Sustained barking for ~4 minutes",
        }
    )
    with patch("services.notifier.notify"):
        handler.handle({"event_type": "bark", "label": "Bark", "confidence": 0.9, "ts": time.time()})

    trigger_calls = [c for c in client.publish.call_args_list if c[0][0] == "barkwatcher/calming/trigger"]
    assert len(trigger_calls) == 1
    payload = json.loads(trigger_calls[0][0][1])
    assert payload["event_type"] == "bark"
    assert payload["count"] == 8


def test_no_trigger_when_no_sustained():
    handler, db, emb, client = _make_handler()
    handler.tracker.record = MagicMock(return_value=None)
    handler.handle({"event_type": "bark", "label": "Bark", "confidence": 0.8, "ts": time.time()})
    trigger_calls = [c for c in client.publish.call_args_list if c[0][0] == "barkwatcher/calming/trigger"]
    assert len(trigger_calls) == 0


def test_on_connect_subscribes_to_both_topics():
    """FrigateEventListener.on_connect must subscribe to both frigate/events and audio/events."""
    from config import AudioConfig, Config

    cfg = Config()
    cfg.audio = AudioConfig(mqtt_events_topic="barkwatcher/audio/events", mqtt_qos=1)

    with (
        patch("services.mqtt_listener.get_config", return_value=cfg),
        patch("services.mqtt_listener.get_db"),
        patch("services.mqtt_listener.get_embedding_service"),
        patch("services.mqtt_listener.mqtt") as mock_mqtt,
    ):
        fake_client = MagicMock()
        mock_mqtt.Client.return_value = fake_client

        from services.mqtt_listener import FrigateEventListener

        listener = FrigateEventListener(mqtt_host="localhost", mqtt_port=1883)

    # Simulate on_connect call
    listener.on_connect(fake_client, None, None, 0)

    subscribed = [c[0][0] for c in fake_client.subscribe.call_args_list]
    assert "frigate/events" in subscribed
    assert "barkwatcher/audio/events" in subscribed


def test_on_message_routes_audio_to_handler():
    """on_message must call _audio_handler.handle for audio topic messages."""
    from config import AudioConfig, Config

    cfg = Config()
    cfg.audio = AudioConfig(mqtt_events_topic="barkwatcher/audio/events", mqtt_qos=1)

    with (
        patch("services.mqtt_listener.get_config", return_value=cfg),
        patch("services.mqtt_listener.get_db"),
        patch("services.mqtt_listener.get_embedding_service"),
        patch("services.mqtt_listener.mqtt") as mock_mqtt,
    ):
        fake_client = MagicMock()
        mock_mqtt.Client.return_value = fake_client

        from services.mqtt_listener import FrigateEventListener

        listener = FrigateEventListener()

    listener._audio_handler = MagicMock()
    payload = {"event_type": "bark", "label": "Bark", "confidence": 0.9, "ts": time.time()}

    msg = MagicMock()
    msg.topic = "barkwatcher/audio/events"
    msg.payload = json.dumps(payload).encode()

    listener.on_message(None, None, msg)
    assert listener._audio_handler.handle.called
    assert listener._audio_handler.handle.call_args[0][0] == payload
