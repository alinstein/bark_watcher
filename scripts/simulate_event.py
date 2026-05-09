import json
import time

import paho.mqtt.client as mqtt

# Simulate a Frigate "end" event
event = {
    "type": "end",
    "before": {},
    "after": {
        "id": "1234567890.123456-abc123",
        "camera": "puppy_cam",
        "label": "dog",
        "score": 0.95,
        "box": [100, 100, 200, 200],
        "area": 12345,
        "region": [0, 0, 1920, 1080],
        "current_zones": ["living_room"],
        "has_snapshot": True,
        "has_clip": True,
        "start_time": time.time() - 30,
        "end_time": time.time(),
        "snapshot_time": time.time() - 15,
    },
}

client = mqtt.Client()
client.connect("localhost", 1883, 60)
client.publish("frigate/events", json.dumps(event))
print("Sent simulated Frigate event")
client.disconnect()
