"""Smoke tests for the FastAPI skeleton and auth dependency."""

import importlib
from unittest.mock import patch

from fastapi.testclient import TestClient


def _build_client(env: dict | None = None) -> TestClient:
    """Reload the api modules under a fresh env so the auth token is re-read."""
    with patch.dict("os.environ", env or {}, clear=False):
        from app.api import deps as deps_mod

        importlib.reload(deps_mod)
        from app.api import main as main_mod

        importlib.reload(main_mod)
        return TestClient(main_mod.app)


def test_root_endpoint():
    client = _build_client({"BARKWATCHER_API_TOKEN": ""})
    r = client.get("/")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "BarkWatcher API"
    assert body["auth_enabled"] is False


def test_liveness_is_unauthenticated():
    client = _build_client({"BARKWATCHER_API_TOKEN": "secret"})
    r = client.get("/api/v1/health/live")
    assert r.status_code == 200
    assert r.json()["status"] == "alive"


def test_health_endpoint_returns_service_map():
    client = _build_client({"BARKWATCHER_API_TOKEN": ""})
    # All checks will fail in the test env (no DB/Frigate/LLM); we just want shape.
    with (
        patch("app.api.routers.health._check_db", return_value=True),
        patch("app.api.routers.health._check_frigate", return_value=False),
        patch("app.api.routers.health._check_llm", return_value=True),
    ):
        r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "degraded"
    assert body["services"] == {"database": True, "frigate": False, "llm": True}


def test_openapi_docs_mounted():
    client = _build_client({"BARKWATCHER_API_TOKEN": ""})
    r = client.get("/api/v1/openapi.json")
    assert r.status_code == 200
    assert "BarkWatcher" in r.json()["info"]["title"]
