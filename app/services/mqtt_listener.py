"""
MQTT Event Listener for Frigate → PostgreSQL Pipeline

Listens to Frigate MQTT events and stores them in PostgreSQL with embeddings.
Now enhanced with VLM (Vision Language Model) capabilities to analyze video frames.
"""

import atexit
import base64
import json
import logging
import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Optional

# Ensure the app/ directory is in sys.path for local (non-Docker) runs
_app_dir = str(Path(__file__).parent.parent)
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)

import paho.mqtt.client as mqtt  # noqa: E402
import requests  # noqa: E402
from config import get_config  # noqa: E402
from PIL import Image  # noqa: E402

from services.behavior_tracker import BehaviorTracker, SustainedRule  # noqa: E402
from services.database import get_db  # noqa: E402
from services.embedding import get_embedding_service  # noqa: E402

logger = logging.getLogger(__name__)


# ── Deduplication ─────────────────────────────────────────────────────────────
class _TTLSet:
    """Thread-safe set that auto-expires entries after `ttl` seconds."""

    def __init__(self, ttl: float = 300):
        self._ttl = ttl
        self._data: dict[str, float] = {}
        self._lock = threading.Lock()

    def add(self, key: str) -> bool:
        """Add key. Returns True if key was NEW, False if already present."""
        now = time.monotonic()
        with self._lock:
            self._evict(now)
            if key in self._data:
                return False
            self._data[key] = now
            return True

    def _evict(self, now: float):
        cutoff = now - self._ttl
        self._data = {k: v for k, v in self._data.items() if v > cutoff}


# ── Retry helper ──────────────────────────────────────────────────────────────


def _retry(func, *, max_retries: int = 3, base_delay: float = 1.0, description: str = ""):
    """Retry `func()` with exponential backoff. Returns result or raises last error."""
    last_err = None
    for attempt in range(max_retries):
        try:
            return func()
        except Exception as e:
            last_err = e
            delay = base_delay * (2**attempt)
            logger.warning(
                "%s failed (attempt %d/%d): %s — retrying in %.1fs",
                description,
                attempt + 1,
                max_retries,
                e,
                delay,
            )
            time.sleep(delay)
    raise last_err  # type: ignore[misc]


# Constants
FRIGATE_URL = os.getenv("FRIGATE_URL", "http://frigate:5000")
VLLM_URL = os.getenv("VLLM_URL", "http://vllm:8000/v1")
MQTT_USERNAME = os.getenv("MQTT_USERNAME")
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD")


class VideoAnalyzer:
    """Handles interaction with Frigate API and VLM."""

    def __init__(self):
        cfg = get_config()
        self.frigate_url = FRIGATE_URL
        self.vllm_url = VLLM_URL
        self.model = cfg.get_current_provider().model
        self.prompt_template = cfg.vlm.prompt_template
        self.max_tokens = cfg.vlm.max_tokens

    def get_event_snapshot(self, event_id: str) -> Optional[Image.Image]:
        """Fetch the best snapshot for an event from Frigate (with retry)."""

        def _fetch():
            url = f"{self.frigate_url}/api/events/{event_id}/snapshot.jpg"
            response = requests.get(url, timeout=10)
            if response.status_code == 200:
                return Image.open(BytesIO(response.content))
            raise RuntimeError(f"HTTP {response.status_code}")

        try:
            return _retry(_fetch, max_retries=3, base_delay=2.0, description=f"snapshot({event_id})")
        except Exception as e:
            logger.error(f"Error fetching snapshot after retries: {e}")
            return None

    def analyze_event(self, event_id: str, label: str, camera: str) -> str:
        """
        Analyze an event using the VLM.

        Currently uses a single high-quality snapshot.
        TODO: Upgrade to multi-frame analysis when vLLM token limits allow.
        """
        image = self.get_event_snapshot(event_id)
        if not image:
            return f"A {label} was detected on camera {camera}, but no image was available."

        # Resize if necessary to save tokens (optional, VLM handles this usually)
        # image.thumbnail((1024, 1024))

        # Convert to base64
        buffered = BytesIO()
        image.save(buffered, format="JPEG")
        img_str = base64.b64encode(buffered.getvalue()).decode("utf-8")

        prompt = self.prompt_template.format(label=label)

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{img_str}"},
                        },
                    ],
                }
            ],
            "max_tokens": self.max_tokens,
        }

        # TODO what is max_token mean?
        def _call_vlm():
            response = requests.post(f"{self.vllm_url}/chat/completions", json=payload, timeout=30)
            if response.status_code == 200:
                return response.json()["choices"][0]["message"]["content"]
            raise RuntimeError(f"VLM HTTP {response.status_code}: {response.text[:200]}")

        try:
            description = _retry(_call_vlm, max_retries=2, base_delay=3.0, description=f"VLM({event_id})")
            logger.info(f"VLM Analysis for {event_id}: {description}")
            return description
        except Exception as e:
            logger.error(f"VLM Request Failed after retries: {e}")
            return f"A {label} was detected. (Analysis failed)"


# Per-event-type cooldown for the internal `barkwatcher/audio/events` topic.
# Frigate's audio state topic should fire ~once per agitation episode (debounced
# server-side), but a misbehaving broker or rapid OFF→ON flapping could cause
# duplicate inserts. This drops a same-type event arriving within N seconds of
# the previous one. Tracked per event_type ("bark"/"whine"/"howl") in
# `_AudioHandler._last_event_times`.
_AUDIO_COOLDOWN_SECONDS = 5.0

# Maps Frigate's audio classifier labels (used in topic `frigate/<cam>/audio/<label>`)
# to our internal event_type. Anything not in this map is ignored.
_FRIGATE_AUDIO_LABEL_MAP = {
    "bark": "bark",
    "whimper_(dog)": "whine",
    "growling": "bark",  # growl → bark (closest existing agitation type)
    "howl": "howl",
}


def _build_audio_tracker() -> BehaviorTracker:
    """Build a BehaviorTracker from the sustained_rules config block."""
    rules = []
    for raw in get_config().sustained_rules:
        rules.append(
            SustainedRule(
                event_type=raw["event_type"],
                window_seconds=float(raw.get("window_seconds", 300)),
                min_count=int(raw.get("min_count", 6)),
                cooldown_seconds=float(raw.get("cooldown_seconds", 300)),
                priority=raw.get("priority", "warning"),
            )
        )
    return BehaviorTracker(rules=rules)


class _AudioHandler:
    """
    Handles audio events published to barkwatcher/audio/events by the
    audio-classifier container. Runs inside FrigateEventListener on the
    same MQTT client and DB/embedding instances.
    """

    def __init__(self, db, embedding_service, mqtt_client):
        self.db = db
        self.embedding_service = embedding_service
        self.client = mqtt_client
        self.tracker = _build_audio_tracker()
        self.calming_cfg = get_config().calming_agent
        self.audio_cfg = get_config().audio
        self._last_event_times: dict[str, datetime] = {}

    def handle(self, data: dict):
        event_type = data.get("event_type")
        label = data.get("label", "")
        confidence = float(data.get("confidence", 0.0))
        camera = data.get("camera", "")
        ts = data.get("ts")
        now = datetime.fromtimestamp(ts) if ts else datetime.now()

        if not event_type:
            return

        last = self._last_event_times.get(event_type)
        if last and (now - last).total_seconds() < _AUDIO_COOLDOWN_SECONDS:
            return
        self._last_event_times[event_type] = now

        if camera:
            description = f"{label} sound detected on camera {camera}."
        else:
            description = f"{label} sound detected."

        try:
            embedding = self.embedding_service.embed_text(description)
        except Exception as e:
            logger.warning("Audio embedding failed: %s", e)
            embedding = None

        try:
            event_id = self.db.insert_event(
                event_type=event_type,
                description=description,
                confidence=confidence,
                metadata={"source": "audio", "label": label, "camera": camera},
                embedding=embedding,
                timestamp=now,
            )
            logger.info("Stored audio event %s id=%s", event_type, event_id)
        except Exception as e:
            logger.error("Audio DB write failed: %s", e)
            return

        self._record_sustained(event_type, now, event_id)

    def _record_sustained(self, event_type: str, now: datetime, event_id: str):
        sustained = self.tracker.record(event_type, timestamp=now)
        if not sustained:
            return

        logger.info(
            "Sustained behavior: %s (%d detections in %ds)",
            sustained["event_type"],
            sustained["count"],
            sustained["window_seconds"],
        )

        try:
            self.db.insert_alert(
                alert_type=f"sustained_{sustained['event_type']}",
                priority=sustained["priority"],
                message=sustained["message"],
                event_id=event_id,
            )
        except Exception as e:
            logger.warning("Failed to insert sustained alert: %s", e)

        try:
            payload = json.dumps(
                {
                    "event_type": sustained["event_type"],
                    "count": sustained["count"],
                    "window_seconds": sustained["window_seconds"],
                    "ts": time.time(),
                }
            )
            self.client.publish(
                self.calming_cfg.trigger_topic,
                payload,
                qos=1,
                retain=False,
            )
            logger.info("Published calming trigger for %s", sustained["event_type"])
        except Exception as e:
            logger.warning("Calming trigger publish failed: %s", e)


class FrigateEventListener:
    """
    Listens to Frigate MQTT events and processes them.
    """

    def __init__(
        self,
        mqtt_host: str = "localhost",
        mqtt_port: int = 1883,
        topic_prefix: str = "frigate",
    ):
        self.mqtt_host = mqtt_host
        self.mqtt_port = mqtt_port
        self.topic_prefix = topic_prefix

        self.db = get_db()
        self.embedding_service = get_embedding_service()
        self.analyzer = VideoAnalyzer()
        self.alerts_config = get_config().alerts
        self._seen_events = _TTLSet(ttl=300)  # 5 min dedup window

        self.client = mqtt.Client()
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        if MQTT_USERNAME:
            self.client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
            logger.info("MQTT authentication enabled for user: %s", MQTT_USERNAME)

        # ThreadPoolExecutor offloads VLM calls (5-15s each) so the MQTT
        # network loop stays responsive. Worker count is config-driven.
        vlm_workers = get_config().vlm.workers
        self.executor = ThreadPoolExecutor(max_workers=vlm_workers)
        self._audio_handler = _AudioHandler(self.db, self.embedding_service, self.client)
        self._audio_topic = get_config().audio.mqtt_events_topic
        self._audio_qos = get_config().audio.mqtt_qos
        self._dbfs_threshold = get_config().audio.dbfs_threshold
        # Per-camera: tracks the most-recently-seen ON-state label (e.g. "bark").
        # Updated by _handle_frigate_audio_state on every ON message.
        # Cleared on OFF so dBFS spikes after an episode don't ghost-count.
        self._last_audio_label: dict[str, str] = {}
        logger.info("FrigateEventListener initialized with ThreadPoolExecutor (%d workers)", vlm_workers)

    def on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            logger.info(f"Connected to MQTT broker at {self.mqtt_host}:{self.mqtt_port}")
            client.subscribe(f"{self.topic_prefix}/events")
            # Audio state: "ON"/"OFF" payloads, one per episode (bark start/end)
            client.subscribe(f"{self.topic_prefix}/+/audio/+", qos=0)
            # Audio dBFS metric: continuous float published every ~1s per audio cycle
            client.subscribe(f"{self.topic_prefix}/+/audio/dBFS", qos=0)
            client.subscribe(self._audio_topic, qos=self._audio_qos)
            logger.info(
                "Subscribed to: %s/events, %s/+/audio/+, %s/+/audio/dBFS, %s",
                self.topic_prefix,
                self.topic_prefix,
                self.topic_prefix,
                self._audio_topic,
            )
        else:
            logger.error(f"Failed to connect to MQTT broker. Code: {rc}")

    def on_message(self, client, userdata, msg):
        topic = msg.topic
        try:
            parts = topic.split("/")
            # Frigate audio topics: frigate/<cam>/audio/<segment>
            # Both state (ON/OFF) and dBFS metrics land here — not JSON.
            if len(parts) == 4 and parts[0] == self.topic_prefix and parts[2] == "audio":
                camera, segment = parts[1], parts[3]
                if segment == "dBFS":
                    self._handle_frigate_audio_dbfs(camera, msg.payload.decode().strip())
                else:
                    # segment is a label like "bark"; payload is "ON" or "OFF"
                    self._handle_frigate_audio_state(camera, segment, msg.payload.decode().strip())
                return

            # JSON topics from here on.
            payload = json.loads(msg.payload.decode())
            if topic == self._audio_topic:
                # Internal republished audio events — lightweight, handle inline.
                self._audio_handler.handle(payload)
            elif topic == f"{self.topic_prefix}/events":
                # VLM calls can take 10s+ — offload so the MQTT loop stays responsive.
                self.executor.submit(self.handle_detection_event, payload)
        except Exception as e:
            logger.error("Error processing MQTT message %s: %s", topic, e, exc_info=True)

    def _handle_frigate_audio_state(self, camera: str, label: str, state: str):
        """
        Track Frigate ON/OFF audio state per camera.

        ON  → remember the mapped event_type for this camera so dBFS spikes can
              be classified. Also republish one event immediately so calming agent
              is notified even if dBFS never crosses the threshold.
        OFF → clear the stored label; dBFS spikes after the episode don't count.
        """
        event_type = _FRIGATE_AUDIO_LABEL_MAP.get(label)
        if event_type is None:
            return  # label not in our map — ignore

        if state == "ON":
            self._last_audio_label[camera] = event_type
            logger.debug("Audio ON: camera=%s label=%s → event_type=%s", camera, label, event_type)
            # Publish one event immediately on episode start so BehaviorTracker
            # gets at least one count even if dBFS never crosses the threshold.
            payload = {
                "event_type": event_type,
                "label": label,
                "confidence": 1.0,
                "ts": time.time(),
                "camera": camera,
            }
            try:
                self.client.publish(self._audio_topic, json.dumps(payload), qos=self._audio_qos, retain=False)
            except Exception as e:
                logger.warning("Failed to republish audio ON event: %s", e)
        elif state == "OFF":
            self._last_audio_label.pop(camera, None)
            logger.debug("Audio OFF: camera=%s label=%s — cleared label", camera, label)

    def _handle_frigate_audio_dbfs(self, camera: str, raw_value: str):
        """
        Option C: treat loud dBFS cycles as per-bark detection events.

        Frigate publishes `frigate/<cam>/audio/dBFS` every ~1s while audio is
        enabled. If the level exceeds `_dbfs_threshold` AND we have an active
        ON-state label for that camera, we feed one audio event to the handler
        (which rate-limits via `_AUDIO_COOLDOWN_SECONDS` so it won't flood the DB).
        This gives BehaviorTracker the min_count events it needs for sustained
        detection, without relying on one ON per episode.
        """
        try:
            dbfs = float(raw_value)
        except ValueError:
            return

        if dbfs < self._dbfs_threshold:
            return  # quiet — not loud enough to count

        event_type = self._last_audio_label.get(camera)
        if not event_type:
            return  # no active label for this camera — can't classify

        payload = {
            "event_type": event_type,
            "label": event_type,
            "confidence": 1.0,
            "ts": time.time(),
            "camera": camera,
        }
        # Publish to internal topic so calming agent also receives these cycles.
        try:
            self.client.publish(self._audio_topic, json.dumps(payload), qos=self._audio_qos, retain=False)
        except Exception as e:
            logger.warning("Failed to publish dBFS-triggered audio event: %s", e)

    def handle_detection_event(self, event_data: dict):
        event_type = event_data.get("type")
        after = event_data.get("after", {})

        # Only process "end" events (when we have the full clip/snapshot data)
        if event_type != "end":
            return

        event_id = after.get("id")
        camera = after.get("camera")
        label = after.get("label")
        score = after.get("score", 0)

        if label not in ["dog", "person"]:
            return

        # Deduplication — skip if this frigate event was already processed
        if not self._seen_events.add(event_id):
            logger.debug("Skipping duplicate event %s", event_id)
            return

        t0 = time.monotonic()
        logger.info(f"Processing {label} event: {event_id} from {camera}")

        # 1. Analyze with VLM
        description = self.analyzer.analyze_event(event_id, label, camera)

        # 2. Add structural metadata
        start_time = after.get("start_time")
        end_time = after.get("end_time")
        duration = end_time - start_time if end_time and start_time else 0
        zones = after.get("current_zones", [])

        # 3. Generate Embedding
        embedding = None
        if description:
            try:
                embedding = self.embedding_service.embed_text(description)
            except Exception as e:
                logger.warning(f"Failed to generate embedding: {e}")

        # 4. Store in DB
        stored_id = self.store_event(
            event_id=event_id,
            camera=camera,
            label=label,
            score=score,
            description=description,
            embedding=embedding,
            start_time=datetime.fromtimestamp(start_time) if start_time else None,
            end_time=datetime.fromtimestamp(end_time) if end_time else None,
            duration=duration,
            zones=zones,
            metadata=after,
        )

        # 5. Fire any matching alerts
        if stored_id and description:
            self._check_and_fire_alerts(stored_id, description, duration)

        elapsed = time.monotonic() - t0
        logger.info("Event %s processed in %.1fs (label=%s, camera=%s)", event_id, elapsed, label, camera)

    def _check_and_fire_alerts(self, event_id: str, description: str, duration: float):
        """Check VLM description against configured alert behaviors and insert alerts."""
        if not self.alerts_config.enabled:
            return
        # TODO why are ther some many alerts. there should ononly be one alert right?
        description_lower = description.lower()
        for behavior in self.alerts_config.behaviors:
            # Match if any word from the behavior name appears in the description
            keywords = behavior.name.replace("_", " ").split()
            if not any(kw in description_lower for kw in keywords):
                continue

            # Check duration threshold if set
            if behavior.duration_threshold is not None and duration < behavior.duration_threshold:
                continue

            try:
                self.db.insert_alert(
                    alert_type=behavior.name,
                    priority=behavior.priority,
                    message=behavior.message,
                    event_id=event_id,
                )
                logger.info("Alert fired: %s (priority=%s)", behavior.name, behavior.priority)
            except Exception as e:
                logger.error("Failed to insert alert %s: %s", behavior.name, e)

    def store_event(  # noqa: PLR0913
        self,
        event_id,
        camera,
        label,
        score,
        description,
        embedding,
        start_time,
        end_time,
        duration,
        zones,
        metadata,
    ) -> Optional[str]:
        """Store event in PostgreSQL via DatabaseService. Returns the inserted row UUID."""
        try:
            full_metadata = {
                **metadata,
                "frigate_id": event_id,
                "camera": camera,
                "zones": zones,
                "ai_analysis_model": self.analyzer.model,
            }

            row_id = self.db.insert_event(
                event_type=label,
                description=description,
                confidence=score,
                duration_seconds=duration,
                metadata=full_metadata,
                embedding=embedding,
                timestamp=start_time or datetime.now(),
            )

            logger.info(f"Stored event {event_id} in database (row={row_id})")
            return row_id

        except Exception as e:
            logger.error(f"Failed to store event {event_id}: {e}", exc_info=True)
            return None


def main():
    """Run the MQTT listener as a standalone service."""
    from services.logging_setup import setup_logging

    setup_logging()

    mqtt_host = os.getenv("MQTT_HOST", "localhost")
    mqtt_port = int(os.getenv("MQTT_PORT", "1883"))

    listener = FrigateEventListener(mqtt_host=mqtt_host, mqtt_port=mqtt_port)

    def _shutdown(signum=None, frame=None):
        logger.info("Shutting down MQTT listener...")
        listener.client.disconnect()
        listener.executor.shutdown(wait=True)
        listener.db.close()
        logger.info("Shutdown complete.")
        sys.exit(0)

    # Register shutdown for SIGTERM (Docker stop) and SIGINT (Ctrl-C)
    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    # Also register with atexit as a safety net
    atexit.register(listener.executor.shutdown, wait=False)
    atexit.register(listener.db.close)

    # Connect with retry — broker may not be ready yet
    def _connect():
        listener.client.connect(listener.mqtt_host, listener.mqtt_port, 60)

    try:
        _retry(_connect, max_retries=10, base_delay=2.0, description="MQTT connect")
        listener.client.loop_forever()
    except KeyboardInterrupt:
        _shutdown()


if __name__ == "__main__":
    main()
