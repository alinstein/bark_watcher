#!/usr/bin/env python3
"""
Host-side comfort sound player for BarkWatcher.

Runs OUTSIDE Docker on the machine that owns the Bluetooth speaker. Subscribes
to the `barkwatcher/comfort/play` MQTT topic and plays the requested sound via
the system audio stack (PulseAudio / PipeWire → BlueZ → Bluetooth speaker).

Sounds live in a directory (default: ./sounds/) and are referenced by logical
name. Example mapping:

    sounds/
      calm_voice.mp3
      white_noise.mp3
      heartbeat.mp3

Setup (Ubuntu / PopOS, one-time):
    1. bluetoothctl → scan on → pair <MAC> → trust <MAC> → connect <MAC>
    2. Confirm speaker appears: `pactl list sinks short`
    3. Set as default: `pactl set-default-sink <sink_name>`
    4. Test: `paplay /usr/share/sounds/alsa/Front_Center.wav`
    5. Run this script: `python scripts/comfort_player_host.py`

Env vars:
    COMFORT_MQTT_HOST   default: localhost
    COMFORT_MQTT_PORT   default: 1883
    COMFORT_MQTT_TOPIC  default: barkwatcher/comfort/play
    COMFORT_SOUNDS_DIR  default: ./sounds
    COMFORT_PLAYER_CMD  default: auto-detect (paplay > mpg123 > ffplay)
"""

import json
import logging
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

try:
    import paho.mqtt.client as mqtt
except ImportError:
    print("paho-mqtt is required. Install with: pip install paho-mqtt", file=sys.stderr)
    sys.exit(1)

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
logger = logging.getLogger("comfort_host")

HOST = os.getenv("COMFORT_MQTT_HOST", "localhost")
PORT = int(os.getenv("COMFORT_MQTT_PORT", "1883"))
TOPIC = os.getenv("COMFORT_MQTT_TOPIC", "barkwatcher/comfort/play")
SOUNDS_DIR = Path(os.getenv("COMFORT_SOUNDS_DIR", "./sounds")).resolve()
PLAYER_CMD = os.getenv("COMFORT_PLAYER_CMD", "")

_AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".flac", ".m4a")


def _detect_player() -> list[str] | None:
    """Pick an installed CLI player. Returns argv prefix or None."""
    if PLAYER_CMD:
        return PLAYER_CMD.split()
    for cmd in ("paplay", "mpg123", "ffplay"):
        if shutil.which(cmd):
            if cmd == "ffplay":
                return ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]
            if cmd == "mpg123":
                return ["mpg123", "-q"]
            return ["paplay"]
    return None


def _resolve_sound(name: str) -> Path | None:
    """Look up a sound by logical name or filename. Refuses path traversal."""
    if not name or "/" in name or ".." in name:
        logger.warning("Rejected sound name: %r", name)
        return None
    direct = SOUNDS_DIR / name
    if direct.is_file():
        return direct
    for ext in _AUDIO_EXTENSIONS:
        candidate = SOUNDS_DIR / f"{name}{ext}"
        if candidate.is_file():
            return candidate
    return None


def _play(path: Path, volume: float, loop: int, player: list[str]) -> None:
    # paplay supports --volume 0-65536; other players don't take volume flags.
    env = os.environ.copy()
    loop = max(1, min(int(loop), 5))
    for i in range(loop):
        logger.info("Playing %s (%d/%d)", path.name, i + 1, loop)
        argv = list(player)
        if player[0] == "paplay":
            argv += [f"--volume={int(max(0.0, min(1.0, volume)) * 65536)}"]
        argv += [str(path)]
        try:
            subprocess.run(argv, env=env, check=False, timeout=120)
        except subprocess.TimeoutExpired:
            logger.warning("Playback timed out for %s", path)


def on_connect(client, userdata, flags, rc):
    if rc == 0:
        client.subscribe(TOPIC, qos=1)
        logger.info("Subscribed to %s", TOPIC)
    else:
        logger.error("MQTT connect failed rc=%s", rc)


def on_message(client, userdata, msg):
    player = userdata["player"]
    try:
        data = json.loads(msg.payload.decode("utf-8"))
    except Exception as e:
        logger.warning("Bad payload: %s", e)
        return

    sound = data.get("sound", "")
    volume = float(data.get("volume", 0.6))
    loop = int(data.get("loop", 1))
    reason = data.get("reason", "")

    path = _resolve_sound(sound)
    if path is None:
        logger.warning("Sound not found: %s (in %s)", sound, SOUNDS_DIR)
        return

    logger.info("Comfort request: sound=%s reason=%s", sound, reason)
    _play(path, volume=volume, loop=loop, player=player)


def main():
    if not SOUNDS_DIR.is_dir():
        logger.error("Sounds directory not found: %s — create it and drop mp3/wav files in.", SOUNDS_DIR)
        sys.exit(1)

    player = _detect_player()
    if player is None:
        logger.error("No audio player found. Install one of: paplay (pulseaudio-utils), mpg123, ffplay.")
        sys.exit(1)
    logger.info("Using player: %s", " ".join(player))
    logger.info("Sounds dir: %s", SOUNDS_DIR)

    client = mqtt.Client(client_id="barkwatcher-comfort-host", clean_session=True, userdata={"player": player})
    client.on_connect = on_connect
    client.on_message = on_message

    def _shutdown(sig, frame):
        logger.info("Shutting down…")
        client.loop_stop()
        client.disconnect()
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    logger.info("Connecting to MQTT %s:%d", HOST, PORT)
    client.connect(HOST, PORT, keepalive=60)
    client.loop_forever()


if __name__ == "__main__":
    main()
