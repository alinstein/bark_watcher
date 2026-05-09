"""Tests for the read-only API routers (events, cameras, alerts, analytics, summaries)."""

import importlib
from datetime import date, datetime
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


def _build_client() -> TestClient:
    with patch.dict("os.environ", {"BARKWATCHER_API_TOKEN": ""}, clear=False):
        from app.api import deps as deps_mod

        importlib.reload(deps_mod)
        from app.api import main as main_mod

        importlib.reload(main_mod)
        return TestClient(main_mod.app)


# ── events ─────────────────────────────────────────────────────


def _event_row(idx: int = 1) -> dict:
    return {
        "id": f"00000000-0000-0000-0000-00000000000{idx}",
        "timestamp": datetime(2026, 4, 11, 10, 0, idx),
        "event_type": "dog",
        "description": "Puppy is sleeping",
        "confidence": 0.95,
        "duration_seconds": 12.0,
        "metadata": '{"camera": "puppy_cam"}',
    }


def test_list_events_paginated():
    db = MagicMock()
    db.get_events_by_date.return_value = [_event_row(1), _event_row(2)]
    db.count_events_by_date.return_value = 42
    with patch("services.database.get_db", return_value=db):
        client = _build_client()
        r = client.get("/api/v1/events?limit=2&offset=0")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 42
    assert body["limit"] == 2
    assert len(body["items"]) == 2
    assert body["items"][0]["metadata"]["camera"] == "puppy_cam"


def test_recent_events():
    db = MagicMock()
    db.get_recent_events.return_value = [_event_row(3)]
    with patch("services.database.get_db", return_value=db):
        client = _build_client()
        r = client.get("/api/v1/events/recent?limit=5")
    assert r.status_code == 200
    assert len(r.json()) == 1
    db.get_recent_events.assert_called_once_with(limit=5)


def test_get_event_404():
    db = MagicMock()
    db.get_event_by_id.return_value = None
    with patch("services.database.get_db", return_value=db):
        client = _build_client()
        r = client.get("/api/v1/events/missing")
    assert r.status_code == 404


def test_get_event_ok():
    db = MagicMock()
    db.get_event_by_id.return_value = _event_row(7)
    with patch("services.database.get_db", return_value=db):
        client = _build_client()
        r = client.get("/api/v1/events/00000000-0000-0000-0000-000000000007")
    assert r.status_code == 200
    assert r.json()["event_type"] == "dog"


# ── cameras ────────────────────────────────────────────────────


def test_list_cameras():
    db = MagicMock()
    db.count_events_by_camera_today.return_value = {"puppy_cam": 4}

    fake_cfg = MagicMock()
    fake_cfg.frigate.url = "http://frigate:5000"

    with (
        patch("services.database.get_db", return_value=db),
        patch("config.get_config", return_value=fake_cfg),
        patch("app.api.routers.cameras.requests.get") as rget,
    ):
        rget.return_value = MagicMock(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"cameras": {"puppy_cam": {}, "back_yard": {}}},
        )
        client = _build_client()
        r = client.get("/api/v1/cameras")

    assert r.status_code == 200
    body = r.json()
    assert {c["name"] for c in body} == {"puppy_cam", "back_yard"}
    by_name = {c["name"]: c for c in body}
    assert by_name["puppy_cam"]["events_today"] == 4
    assert by_name["back_yard"]["events_today"] == 0


def test_camera_snapshot_proxy():
    fake_cfg = MagicMock()
    fake_cfg.frigate.url = "http://frigate:5000"
    with patch("config.get_config", return_value=fake_cfg), patch("app.api.routers.cameras.requests.get") as rget:
        rget.return_value = MagicMock(status_code=200, content=b"FAKEJPEGBYTES")
        client = _build_client()
        r = client.get("/api/v1/cameras/puppy_cam/snapshot")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert r.content == b"FAKEJPEGBYTES"


def test_camera_snapshot_rejects_traversal():
    client = _build_client()
    r = client.get("/api/v1/cameras/..%2Fetc/snapshot")
    assert r.status_code in (400, 404)


# ── alerts ─────────────────────────────────────────────────────


def test_recent_alerts():
    db = MagicMock()
    db.get_recent_alerts.return_value = [
        {
            "id": "alert-1",
            "timestamp": datetime(2026, 4, 11, 9, 0),
            "alert_type": "bark",
            "priority": "warning",
            "message": "Loud bark",
            "event_id": "evt-1",
            "acknowledged": False,
        }
    ]
    with patch("services.database.get_db", return_value=db):
        client = _build_client()
        r = client.get("/api/v1/alerts/recent")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert body[0]["alert_type"] == "bark"


# ── analytics ──────────────────────────────────────────────────


def test_analytics_stats():
    db = MagicMock()
    db.get_activity_stats.return_value = [
        {"date": date(2026, 4, 11), "event_type": "dog", "count": 12},
        {"date": date(2026, 4, 11), "event_type": "bark", "count": 3},
    ]
    with patch("services.database.get_db", return_value=db):
        client = _build_client()
        r = client.get("/api/v1/analytics/stats?days=3")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 2
    assert body[0]["count"] == 12
    db.get_activity_stats.assert_called_once_with(days=3)


# ── summaries ──────────────────────────────────────────────────


def test_list_summaries():
    db = MagicMock()
    db.get_daily_summaries.return_value = [
        {
            "date": date(2026, 4, 11),
            "summary": "Calm day",
            "activity_score": 42.0,
            "metadata": {"events": 12},
        }
    ]
    with patch("services.database.get_db", return_value=db):
        client = _build_client()
        r = client.get("/api/v1/summaries?days=7")
    assert r.status_code == 200
    body = r.json()
    assert body[0]["summary"] == "Calm day"
    assert body[0]["activity_score"] == 42.0


def test_get_summary_404():
    db = MagicMock()
    db.get_daily_summary.return_value = None
    with patch("services.database.get_db", return_value=db):
        client = _build_client()
        r = client.get("/api/v1/summaries/2026-04-11")
    assert r.status_code == 404
