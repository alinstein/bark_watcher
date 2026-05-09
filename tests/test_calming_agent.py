"""Unit tests for the CalmingSession state machine (fake clock)."""

import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))

from config import CalmingAgentConfig
from services.calming_agent import CalmingSession, State


def _make_session(**overrides) -> CalmingSession:
    defaults = dict(
        enabled=True,
        sounds_dir="sounds",
        sound_filenames=["a.wav", "b.wav", "c.wav"],
        play_interval_seconds=60.0,
        min_session_seconds=20.0,
        calm_threshold_seconds=30.0,
        max_session_seconds=300.0,
        cooldown_seconds=600.0,
        tick_seconds=10.0,
        trigger_topic="barkwatcher/calming/trigger",
        telegram_enabled=True,
    )
    defaults.update(overrides)
    cfg = CalmingAgentConfig(**defaults)
    client = MagicMock()
    session = CalmingSession(cfg, client)
    return session


def _trigger(session: CalmingSession, event_type="bark"):
    with patch.object(session, "_play_next_sound"):
        session.on_trigger({"event_type": event_type, "count": 8, "window_seconds": 300})


def _audio_event(session: CalmingSession, event_type="bark"):
    session.on_audio_event({"event_type": event_type})


def _tick(session: CalmingSession):
    with (
        patch.object(session, "_play_next_sound"),
        patch.object(session, "_persist_session"),
        patch.object(session, "_persist_and_notify"),
    ):
        session.tick()


def test_initial_state_is_idle():
    s = _make_session()
    assert s._state == State.IDLE


def test_trigger_moves_to_active():
    s = _make_session()
    _trigger(s)
    assert s._state == State.ACTIVE


def test_calm_after_silence():
    s = _make_session(min_session_seconds=0, calm_threshold_seconds=0)
    _trigger(s)
    # With both thresholds at 0, the next tick should declare calm.
    with (
        patch.object(s, "_play_next_sound"),
        patch.object(s, "_persist_session"),
        patch.object(s, "_persist_and_notify"),
    ):
        # Give it a fake large last_agitation_ts so silence is detected.
        s._metrics.last_agitation_ts = datetime.now() - timedelta(seconds=60)
        s.tick()
    assert s._state == State.IDLE
    assert s._metrics.outcome == "calm"


def test_no_calm_before_min_session():
    s = _make_session(min_session_seconds=60, calm_threshold_seconds=0)
    _trigger(s)
    # Fake started_at to be only 10s ago — should NOT declare calm yet.
    s._metrics.started_at = datetime.now() - timedelta(seconds=10)
    s._metrics.last_agitation_ts = datetime.now() - timedelta(seconds=90)
    _tick(s)
    assert s._state == State.ACTIVE


def test_escalate_after_max_session():
    s = _make_session(max_session_seconds=10)
    _trigger(s)
    # Fake started_at to be 15s ago and keep agitation recent.
    s._metrics.started_at = datetime.now() - timedelta(seconds=15)
    s._metrics.last_agitation_ts = datetime.now()

    with (
        patch.object(s, "_play_next_sound"),
        patch.object(s, "_persist_session"),
        patch.object(s, "_persist_and_notify"),
    ):
        s.tick()

    assert s._state == State.COOLDOWN
    assert s._metrics.outcome == "escalated"


def test_cooldown_suppresses_retrigger():
    s = _make_session(max_session_seconds=1, cooldown_seconds=600)
    _trigger(s)
    s._metrics.started_at = datetime.now() - timedelta(seconds=10)
    s._metrics.last_agitation_ts = datetime.now()

    with patch.object(s, "_play_next_sound"), patch.object(s, "_persist_and_notify"):
        s.tick()

    assert s._state == State.COOLDOWN

    # Trigger again — should be suppressed.
    _trigger(s)
    assert s._state == State.COOLDOWN


def test_cooldown_expires_and_allows_retrigger():
    s = _make_session(max_session_seconds=1, cooldown_seconds=1)
    _trigger(s)
    s._metrics.started_at = datetime.now() - timedelta(seconds=10)
    s._metrics.last_agitation_ts = datetime.now()

    with patch.object(s, "_play_next_sound"), patch.object(s, "_persist_and_notify"):
        s.tick()

    assert s._state == State.COOLDOWN

    # Wind back the cooldown timer.
    s._cooldown_until = time.monotonic() - 10

    with patch.object(s, "_play_next_sound"):
        s.on_trigger({"event_type": "bark", "count": 6, "window_seconds": 300})

    assert s._state == State.ACTIVE


def test_sound_rotation_cycles_through_filenames():
    s = _make_session()
    _trigger(s)

    with patch("services.comfort_player.play_comfort_sound") as mock_play:
        for _ in range(5):
            s._play_next_sound()

    filenames = [c[1]["sound"] for c in mock_play.call_args_list]
    # Should rotate: a, b, c, a, b
    assert filenames == ["a.wav", "b.wav", "c.wav", "a.wav", "b.wav"]


def test_audio_event_updates_agitation_ts():
    s = _make_session()
    _trigger(s)
    old_ts = s._metrics.last_agitation_ts

    # Small sleep to ensure datetime difference.
    import time as _time

    _time.sleep(0.01)

    _audio_event(s, "bark")
    assert s._metrics.last_agitation_ts > old_ts
    assert s._metrics.audio_event_count == 1


def test_non_agitation_audio_event_ignored():
    s = _make_session()
    _trigger(s)
    old_ts = s._metrics.last_agitation_ts
    _audio_event(s, "dog_playing")  # not a configured sustained_rules event type
    assert s._metrics.last_agitation_ts == old_ts


def test_session_metadata_contains_signals():
    s = _make_session(min_session_seconds=0, calm_threshold_seconds=0)
    _trigger(s)
    _audio_event(s, "bark")
    _audio_event(s, "whine")
    s._metrics.last_agitation_ts = datetime.now() - timedelta(seconds=60)

    captured = []

    def fake_persist(m, silence_elapsed):
        captured.append((m, silence_elapsed))

    with patch.object(s, "_persist_session", side_effect=fake_persist), patch.object(s, "_play_next_sound"):
        s.tick()

    assert len(captured) == 1
    m, silence = captured[0]
    assert m.audio_event_count == 2
    assert silence >= 30
