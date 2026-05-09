"""
BarkWatcher Calming Agent

Listens for sustained bark/whine/howl triggers on MQTT, plays rotating
owner-voice comfort sounds via the host-side speaker, and escalates to
Telegram if the puppy isn't calm after max_session_seconds.

State machine per session:
  IDLE → ACTIVE (on trigger) → IDLE (puppy calm) | COOLDOWN (escalated)
  COOLDOWN → IDLE (after cooldown_seconds)

Calm condition (checked every tick_seconds while ACTIVE):
  (now - started_at) >= min_session_seconds
  AND (now - last_agitation_ts) >= calm_threshold_seconds

Run:
    uv run python -m app.services.calming_agent
"""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, auto
from pathlib import Path
from typing import Optional

# Allow running as `python app/services/calming_agent.py` too
_app_dir = str(Path(__file__).parent.parent)
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)

import paho.mqtt.client as mqtt  # noqa: E402
from config import CalmingAgentConfig, get_config  # noqa: E402

from services.database import get_db  # noqa: E402
from services.logging_setup import setup_logging  # noqa: E402

setup_logging()
logger = logging.getLogger(__name__)

MQTT_HOST = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_USERNAME = os.getenv("MQTT_USERNAME")
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD")


def _agitation_types() -> set[str]:
    """Event types that count as agitation during a calming session.

    Derived from `sustained_rules` in config — every behavior that can trigger
    a calming session is also one that should keep it alive while ongoing.
    """
    return {r["event_type"] for r in get_config().sustained_rules}


class State(Enum):
    IDLE = auto()
    ACTIVE = auto()
    COOLDOWN = auto()


@dataclass
class SessionMetrics:
    started_at: datetime = field(default_factory=datetime.now)
    ended_at: Optional[datetime] = None
    last_agitation_ts: Optional[datetime] = None
    audio_event_count: int = 0
    sounds_played: list[str] = field(default_factory=list)
    last_sound_ts: float = 0.0
    sound_index: int = 0
    outcome: str = ""


class CalmingSession:
    """
    Thread-safe state machine.  The MQTT callbacks write state;
    a background tick thread reads + acts on it.
    """

    def __init__(self, cfg: CalmingAgentConfig, mqtt_client: mqtt.Client):
        self.cfg = cfg
        self.client = mqtt_client
        self._state = State.IDLE
        self._lock = threading.Lock()
        self._metrics: Optional[SessionMetrics] = None
        self._cooldown_until: float = 0.0
        self._sound_files = self._discover_sounds()

    def _discover_sounds(self) -> list[str]:
        if self.cfg.sound_filenames:
            return list(self.cfg.sound_filenames)
        sounds_dir = Path(self.cfg.sounds_dir)
        if sounds_dir.exists():
            return sorted(str(p.name) for p in sounds_dir.glob("*.wav"))
        return []

    # ── External events (called from MQTT callbacks) ──────────────────────────

    def on_trigger(self, payload: dict):
        with self._lock:
            if self._state == State.COOLDOWN:
                if time.monotonic() < self._cooldown_until:
                    logger.info("Calming trigger suppressed — in cooldown.")
                    return
                self._state = State.IDLE

            if self._state != State.IDLE:
                logger.debug("Trigger received while already ACTIVE — ignored.")
                return

            self._state = State.ACTIVE
            self._metrics = SessionMetrics()
            # Seed agitation ts to now so silence timer starts from trigger.
            self._metrics.last_agitation_ts = self._metrics.started_at
            logger.info("Calming session STARTED (event_type=%s)", payload.get("event_type"))

        # Play first sound immediately (outside lock to avoid deadlock on pub).
        self._play_next_sound()

    def on_audio_event(self, payload: dict):
        event_type = payload.get("event_type", "")
        if event_type not in _agitation_types():
            return
        with self._lock:
            if self._state != State.ACTIVE or self._metrics is None:
                return
            self._metrics.last_agitation_ts = datetime.now()
            self._metrics.audio_event_count += 1

    # ── Tick (called from background thread) ──────────────────────────────────

    def tick(self):
        with self._lock:
            if self._state != State.ACTIVE or self._metrics is None:
                return
            m = self._metrics
            now = datetime.now()
            session_elapsed = (now - m.started_at).total_seconds()

            # Check escalation first.
            if session_elapsed >= self.cfg.max_session_seconds:
                self._escalate(m, now)
                return

            # Check calm.
            if session_elapsed >= self.cfg.min_session_seconds:
                last_ag = m.last_agitation_ts or m.started_at
                silence_elapsed = (now - last_ag).total_seconds()
                if silence_elapsed >= self.cfg.calm_threshold_seconds:
                    self._declare_calm(m, now, silence_elapsed)
                    return

        # Play a sound if it's time (outside lock).
        with self._lock:
            if self._state != State.ACTIVE or self._metrics is None:
                return
            elapsed_since_sound = time.monotonic() - self._metrics.last_sound_ts
        if elapsed_since_sound >= self.cfg.play_interval_seconds:
            self._play_next_sound()

    # ── Transitions (called under lock) ───────────────────────────────────────

    def _declare_calm(self, m: SessionMetrics, now: datetime, silence_elapsed: float):
        m.ended_at = now
        m.outcome = "calm"
        self._state = State.IDLE
        logger.info(
            "Calming session CALM — duration=%.0fs sounds=%d",
            (now - m.started_at).total_seconds(),
            len(m.sounds_played),
        )
        t = threading.Thread(target=self._persist_session, args=(m, silence_elapsed), daemon=True)
        t.start()

    def _escalate(self, m: SessionMetrics, now: datetime):
        m.ended_at = now
        m.outcome = "escalated"
        self._state = State.COOLDOWN
        self._cooldown_until = time.monotonic() + self.cfg.cooldown_seconds
        logger.warning(
            "Calming session ESCALATED — duration=%.0fs sounds=%d — sending Telegram",
            (now - m.started_at).total_seconds(),
            len(m.sounds_played),
        )
        threading.Thread(target=self._persist_and_notify, args=(m,), daemon=True).start()

    # ── Side-effects (run off the lock in daemon threads) ─────────────────────

    def _play_next_sound(self):
        if not self._sound_files:
            logger.warning("No sound files configured — cannot play comfort sound.")
            return
        with self._lock:
            if self._metrics is None:
                return
            idx = self._metrics.sound_index % len(self._sound_files)
            sound = self._sound_files[idx]
            self._metrics.sound_index += 1
            self._metrics.sounds_played.append(sound)
            self._metrics.last_sound_ts = time.monotonic()

        try:
            from services.comfort_player import play_comfort_sound

            play_comfort_sound(sound=sound, reason="calming_agent", volume=0.7)
            logger.info("Comfort sound queued: %s", sound)
        except Exception as e:
            logger.warning("play_comfort_sound failed: %s", e)

    def _persist_session(self, m: SessionMetrics, silence_elapsed: float):
        try:
            db = get_db()
            now = m.ended_at or datetime.now()
            last_ag = m.last_agitation_ts
            metadata = {
                "outcome": m.outcome,
                "started_at": m.started_at.isoformat(),
                "ended_at": now.isoformat(),
                "duration_seconds": round((now - m.started_at).total_seconds()),
                "sounds_played": m.sounds_played,
                "signals": {
                    "audio_events_during_session": m.audio_event_count,
                    "last_audio_event_at": last_ag.isoformat() if last_ag else None,
                    "silence_seconds_at_end": round(silence_elapsed),
                },
            }
            db.insert_event(
                event_type="calming_session",
                description=f"Calming session ended: {m.outcome}",
                confidence=1.0,
                metadata=metadata,
                timestamp=now,
            )
        except Exception as e:
            logger.error("Failed to persist calming session: %s", e)

    def _persist_and_notify(self, m: SessionMetrics):
        # Persist the event first.
        self._persist_session(m, 0)

        # Insert a high-priority alert.
        try:
            db = get_db()
            db.insert_alert(
                alert_type="calming_failed",
                priority="critical",
                message=(
                    f"Puppy was not calm after {round(self.cfg.max_session_seconds / 60)} minutes. "
                    f"{m.audio_event_count} audio events during session."
                ),
            )
        except Exception as e:
            logger.error("Failed to insert calming_failed alert: %s", e)

        # Send Telegram.
        if not self.cfg.telegram_enabled:
            return
        try:
            from services.notifier import notify

            notify(
                title="BarkWatcher: Puppy needs you!",
                message=(
                    f"Your puppy has been barking/whining for over "
                    f"{round(self.cfg.max_session_seconds / 60)} minutes and the calming "
                    f"sounds haven't helped. Please check in."
                ),
                priority="critical",
                tags=["calming_failed", "escalation"],
            )
        except Exception as e:
            logger.error("Telegram notify failed: %s", e)


class CalmingAgentService:
    """MQTT subscriber + tick loop wiring."""

    def __init__(self):
        self.cfg = get_config().calming_agent
        self.audio_cfg = get_config().audio

        self.client = mqtt.Client(
            client_id="barkwatcher-calming-agent",
            clean_session=False,
        )
        if MQTT_USERNAME:
            self.client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message

        self.session = CalmingSession(self.cfg, self.client)
        self._stop_event = threading.Event()

    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            logger.info("MQTT connected — subscribing to triggers and audio events")
            client.subscribe(self.cfg.trigger_topic, qos=1)
            client.subscribe(self.audio_cfg.mqtt_events_topic, qos=self.audio_cfg.mqtt_qos)
        else:
            logger.error("MQTT connect failed rc=%s", rc)

    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode())
        except Exception:
            return

        if msg.topic == self.cfg.trigger_topic:
            self.session.on_trigger(payload)
        elif msg.topic == self.audio_cfg.mqtt_events_topic:
            self.session.on_audio_event(payload)

    def _tick_loop(self):
        while not self._stop_event.is_set():
            self._stop_event.wait(timeout=self.cfg.tick_seconds)
            if not self._stop_event.is_set():
                try:
                    self.session.tick()
                except Exception as e:
                    logger.error("Tick error: %s", e)

    def run(self):
        for attempt in range(10):
            try:
                self.client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
                break
            except Exception as e:
                delay = min(30, 2 * (2**attempt))
                logger.warning("MQTT connect attempt %d failed (%s) — retrying in %ds", attempt + 1, e, delay)
                time.sleep(delay)
        else:
            logger.error("MQTT connect never succeeded — exiting.")
            sys.exit(1)

        tick_thread = threading.Thread(target=self._tick_loop, daemon=True)
        tick_thread.start()

        self.client.loop_forever()
        self._stop_event.set()

    def shutdown(self):
        self._stop_event.set()
        try:
            self.client.disconnect()
        except Exception:
            pass


def main():
    if not get_config().calming_agent.enabled:
        logger.info("Calming agent disabled in config — exiting.")
        return

    logger.info("BarkWatcher Calming Agent starting")
    service = CalmingAgentService()

    def _shutdown(sig, frame):
        logger.info("Shutdown signal received.")
        service.shutdown()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    service.run()
    logger.info("Calming agent exited.")


if __name__ == "__main__":
    main()
