"""Tests for the chat router."""

import importlib
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


def _build_client() -> TestClient:
    with patch.dict("os.environ", {"BARKWATCHER_API_TOKEN": ""}, clear=False):
        from app.api import deps as deps_mod

        importlib.reload(deps_mod)
        from app.api import main as main_mod

        importlib.reload(main_mod)
        return TestClient(main_mod.app)


def test_chat_sync_returns_assistant_response():
    fake_assistant = MagicMock()
    fake_assistant.chat.return_value = "The puppy is sleeping peacefully."
    with patch("app.api.routers.chat._get_assistant", return_value=fake_assistant):
        client = _build_client()
        r = client.post("/api/v1/chat", json={"message": "What is the puppy doing?", "thread_id": "t1"})
    assert r.status_code == 200
    body = r.json()
    assert body["response"] == "The puppy is sleeping peacefully."
    assert body["thread_id"] == "t1"
    fake_assistant.chat.assert_called_once_with("What is the puppy doing?", "t1")


def test_chat_validation_rejects_empty_message():
    client = _build_client()
    r = client.post("/api/v1/chat", json={"message": "", "thread_id": "t1"})
    assert r.status_code == 422


def test_chat_handles_backend_failure():
    fake_assistant = MagicMock()
    fake_assistant.chat.side_effect = RuntimeError("LLM down")
    with patch("app.api.routers.chat._get_assistant", return_value=fake_assistant):
        client = _build_client()
        r = client.post("/api/v1/chat", json={"message": "hello"})
    assert r.status_code == 502


def test_chat_history_returns_list():
    fake_assistant = MagicMock()
    fake_assistant.get_history.return_value = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello!"},
    ]
    with patch("app.api.routers.chat._get_assistant", return_value=fake_assistant):
        client = _build_client()
        r = client.get("/api/v1/chat/history?thread_id=t1")
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_chat_clear():
    fake_assistant = MagicMock()
    with patch("app.api.routers.chat._get_assistant", return_value=fake_assistant):
        client = _build_client()
        r = client.post("/api/v1/chat/clear?thread_id=t1")
    assert r.status_code == 204
