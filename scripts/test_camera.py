#!/usr/bin/env python3
"""
Diagnostic script to test RTSP camera connectivity and authentication.
Usage: uv run python scripts/test_camera.py
"""

import base64
import hashlib
import socket
import subprocess
import sys
from pathlib import Path

# Load from camera.env
env = {}
env_path = Path(__file__).parent.parent / "camera.env"
for line in env_path.read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, _, v = line.partition("=")
        env[k.strip()] = v.strip()

HOST = env.get("CAMERA_HOST", "192.168.8.213")
PORT = int(env.get("CAMERA_PORT", "554"))
USER = env.get("CAMERA_USERNAME", "")
PASS = env.get("CAMERA_PASSWORD", "")
PATH = env.get("CAMERA_RTSP_PATH", "/stream1")
URI = f"rtsp://{HOST}:{PORT}{PATH}"

PATHS_TO_TRY = [PATH, "/stream2", "/live", "/h264Preview_01_main", "/cam/realmonitor"]


def ok(msg):
    print(f"  [OK] {msg}")


def fail(msg):
    print(f"  [FAIL] {msg}")


def info(msg):
    print(f"  [INFO] {msg}")


def section(title):
    print(f"\n{'=' * 60}")
    print(f"  {title}")
    print("=" * 60)


def rtsp_request(host, port, method, uri, headers=None, timeout=5):
    """Send a raw RTSP request and return the response."""
    req = f"{method} {uri} RTSP/1.0\r\nCSeq: 1\r\nUser-Agent: BarkWatcher-Test\r\n"
    if headers:
        for k, v in headers.items():
            req += f"{k}: {v}\r\n"
    req += "\r\n"
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        s.send(req.encode())
        resp = s.recv(4096).decode(errors="replace")
        s.close()
        return resp
    except Exception as e:
        return f"ERROR: {e}"


def get_digest_auth(user, passwd, realm, nonce, method, uri):
    ha1 = hashlib.md5(f"{user}:{realm}:{passwd}".encode()).hexdigest()
    ha2 = hashlib.md5(f"{method}:{uri}".encode()).hexdigest()
    resp = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode()).hexdigest()
    return f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", response="{resp}"'


def parse_status(resp):
    first = resp.split("\r\n")[0] if resp else ""
    return first


def extract_auth_challenge(resp):
    """Extract realm and nonce from WWW-Authenticate: Digest header."""
    realm, nonce = None, None
    for line in resp.splitlines():
        if line.lower().startswith("www-authenticate: digest"):
            for part in line.split(","):
                part = part.strip()
                if part.lower().startswith("realm="):
                    realm = part.split("=", 1)[1].strip().strip('"')
                if part.lower().startswith("nonce="):
                    nonce = part.split("=", 1)[1].strip().strip('"')
                if "realm=" in part.lower():
                    realm = part.split("=", 1)[1].strip().strip('"').split('"')[0]
                if "nonce=" in part.lower():
                    nonce = part.split("=", 1)[1].strip().strip('"').split('"')[0]
    return realm, nonce


# ── 1. Config ──────────────────────────────────────────────────────────────
section("1. Configuration (from camera.env)")
info(f"Host:     {HOST}:{PORT}")
info(f"Username: {USER}")
info(f"Password: {PASS!r}  (len={len(PASS)})")
info(f"Path:     {PATH}")
info(f"Full URI: {URI}")

# ── 2. TCP Reachability ────────────────────────────────────────────────────
section("2. TCP Connectivity")
try:
    s = socket.create_connection((HOST, PORT), timeout=5)
    s.close()
    ok(f"Port {PORT} is open on {HOST}")
except Exception as e:
    fail(f"Cannot reach {HOST}:{PORT} — {e}")
    sys.exit(1)

# ── 3. OPTIONS (no auth) ───────────────────────────────────────────────────
section("3. RTSP OPTIONS (no auth needed)")
resp = rtsp_request(HOST, PORT, "OPTIONS", URI)
info(parse_status(resp))
if "200" in resp:
    ok("Camera responds to OPTIONS")
else:
    fail("Unexpected OPTIONS response")
    print(resp[:300])

# ── 4. DESCRIBE — collect challenge ───────────────────────────────────────
section("4. RTSP DESCRIBE (get auth challenge)")
resp = rtsp_request(HOST, PORT, "DESCRIBE", URI)
info(parse_status(resp))
realm, nonce = extract_auth_challenge(resp)
info(f"realm={realm!r}  nonce={nonce!r}")
for line in resp.splitlines():
    if "authenticate" in line.lower():
        info(f"  {line}")

# ── 5. Basic Auth ─────────────────────────────────────────────────────────
section("5. DESCRIBE with Basic Auth")
creds = base64.b64encode(f"{USER}:{PASS}".encode()).decode()
info(f"Base64 credentials: {creds}")
resp = rtsp_request(HOST, PORT, "DESCRIBE", URI, {"Authorization": f"Basic {creds}"})
status = parse_status(resp)
info(status)
if "200" in resp:
    ok("Basic auth SUCCESS — camera accepted credentials")
else:
    fail(f"Basic auth failed: {status}")

# ── 6. Digest Auth ────────────────────────────────────────────────────────
section("6. DESCRIBE with Digest Auth")
if realm and nonce:
    auth = get_digest_auth(USER, PASS, realm, nonce, "DESCRIBE", URI)
    info(f"Auth header: {auth}")
    resp = rtsp_request(HOST, PORT, "DESCRIBE", URI, {"Authorization": auth})
    status = parse_status(resp)
    info(status)
    if "200" in resp:
        ok("Digest auth SUCCESS")
    else:
        fail(f"Digest auth failed: {status}")
else:
    fail("Could not extract realm/nonce from challenge")

# ── 7. Try alternate stream paths ─────────────────────────────────────────
section("7. Try alternate stream paths")
for p in PATHS_TO_TRY:
    test_uri = f"rtsp://{HOST}:{PORT}{p}"
    resp = rtsp_request(HOST, PORT, "DESCRIBE", test_uri)
    status = parse_status(resp)
    if "401" in resp:
        realm2, nonce2 = extract_auth_challenge(resp)
        if realm2 and nonce2:
            auth = get_digest_auth(USER, PASS, realm2, nonce2, "DESCRIBE", test_uri)
            resp2 = rtsp_request(HOST, PORT, "DESCRIBE", test_uri, {"Authorization": auth})
            if "200" in resp2:
                ok(f"{p} — Digest auth SUCCESS")
                continue
        # try basic
        resp2 = rtsp_request(HOST, PORT, "DESCRIBE", test_uri, {"Authorization": f"Basic {creds}"})
        if "200" in resp2:
            ok(f"{p} — Basic auth SUCCESS")
        else:
            info(f"{p} — 401 (auth rejected)")
    elif "200" in resp:
        ok(f"{p} — accessible without auth")
    elif "404" in resp:
        info(f"{p} — 404 Not Found")
    else:
        info(f"{p} — {status}")

# ── 8. Lockout detection ──────────────────────────────────────────────────
section("8. Lockout Detection")
info("Tapo cameras block source IPs after repeated failed auth.")
info("Waiting 30 seconds then retrying Basic auth once...")
import time  # noqa: E402

time.sleep(30)
resp = rtsp_request(HOST, PORT, "DESCRIBE", URI, {"Authorization": f"Basic {creds}"})
status = parse_status(resp)
info(f"After 30s wait: {status}")
if "200" in resp:
    ok("SUCCESS after wait — was IP-locked. Credentials are correct.")
elif "401" in resp:
    # Check if it's still rejecting or now shows different error
    fail("Still 401 — either credentials wrong or lockout longer than 30s")
    info("Try: reboot the camera, or wait 5-10 min before running again")
else:
    info(f"Unexpected: {resp[:200]}")

# ── 9. ffmpeg test (host network) ─────────────────────────────────────────
section("9. ffmpeg test (5-second probe)")
import urllib.parse  # noqa: E402

encoded_pass = urllib.parse.quote(PASS, safe="")
ffmpeg_url = f"rtsp://{USER}:{encoded_pass}@{HOST}:{PORT}{PATH}"
info(f"ffmpeg URL: rtsp://{USER}:***@{HOST}:{PORT}{PATH}")
info(f"Encoded password: {encoded_pass!r}")
cmd = ["ffmpeg", "-v", "error", "-rtsp_transport", "tcp", "-i", ffmpeg_url, "-t", "5", "-f", "null", "-"]
try:
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if result.returncode == 0:
        ok("ffmpeg connected and read 5 seconds of video")
    else:
        fail("ffmpeg failed")
        if result.stderr:
            print(result.stderr[:500])
except FileNotFoundError:
    info("ffmpeg not found on host — skipping (install ffmpeg to test)")
except subprocess.TimeoutExpired:
    fail("ffmpeg timed out")

print(f"\n{'=' * 60}")
print("  Done.")
print("=" * 60)
