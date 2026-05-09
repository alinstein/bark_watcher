"""
camera_auth.py — Read camera credentials from camera.env

Usage:
    uv run python scripts/camera_auth.py

Prints the RTSP URL (with credentials) and verifies the camera is reachable.
"""

import sys
from pathlib import Path
from urllib.parse import quote

# Load camera.env from the project root
_env_file = Path(__file__).parent.parent / "camera.env"

if not _env_file.exists():
    print(f"ERROR: {_env_file} not found. Create it from the template.")
    sys.exit(1)


def load_camera_env(path: Path) -> dict:
    """Parse a simple KEY=VALUE env file, ignoring comments and blanks."""
    config = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            # Strip inline comments
            value = value.split("#")[0].strip()
            config[key.strip()] = value
    return config


def get_camera_credentials() -> dict:
    """
    Return camera connection details loaded from camera.env.

    Returns a dict with keys:
        host, port, username, password, rtsp_path, rtsp_url
    """
    cfg = load_camera_env(_env_file)

    host = cfg.get("CAMERA_HOST", "")
    port = cfg.get("CAMERA_PORT", "554")
    username = cfg.get("CAMERA_USERNAME", "")
    password = cfg.get("CAMERA_PASSWORD", "")
    rtsp_path = cfg.get("CAMERA_RTSP_PATH", "/stream1")

    if not host:
        raise ValueError("CAMERA_HOST is not set in camera.env")
    if not username:
        raise ValueError("CAMERA_USERNAME is not set in camera.env")
    if not password:
        raise ValueError("CAMERA_PASSWORD is not set in camera.env")

    # URL-encode credentials in case they contain special characters
    rtsp_url = f"rtsp://{quote(username)}:{quote(password)}@{host}:{port}{rtsp_path}"

    return {
        "host": host,
        "port": int(port),
        "username": username,
        "password": password,
        "rtsp_path": rtsp_path,
        "rtsp_url": rtsp_url,
    }


def check_camera_reachable(host: str, port: int) -> bool:
    """Quick TCP ping to see if the camera RTSP port is open."""
    import socket

    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except (OSError, socket.timeout):
        return False


if __name__ == "__main__":
    creds = get_camera_credentials()

    print(f"Camera host : {creds['host']}")
    print(f"Camera port : {creds['port']}")
    print(f"Username    : {creds['username']}")
    print(f"Password    : {'*' * len(creds['password'])}")
    print(f"RTSP path   : {creds['rtsp_path']}")
    print()

    if check_camera_reachable(creds["host"], creds["port"]):
        print(f"✓ Camera is reachable at {creds['host']}:{creds['port']}")
        print(f"  RTSP URL: {creds['rtsp_url']}")
    else:
        print(f"✗ Cannot reach {creds['host']}:{creds['port']} — check the IP and that the camera is on.")
        sys.exit(1)
