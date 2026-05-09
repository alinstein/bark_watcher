"""Shared fixtures for BarkWatcher tests."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Add app/ to sys.path so service imports resolve
sys.path.insert(0, str(Path(__file__).parent.parent / "app"))


@pytest.fixture
def mock_db():
    """Mock DatabaseService that returns canned data."""
    db = MagicMock()
    db.get_events_by_date.return_value = [
        {
            "id": "aaa-111",
            "timestamp": None,
            "event_type": "dog",
            "description": "Puppy is sleeping",
            "confidence": 0.95,
            "duration_seconds": 12.0,
            "metadata": '{"frigate_id": "f-001", "camera": "puppy_cam"}',
        }
    ]
    db.get_recent_events.return_value = db.get_events_by_date.return_value
    db.get_unacknowledged_alerts.return_value = []
    db.get_activity_stats.return_value = [
        {"date": __import__("datetime").date.today(), "event_type": "dog", "count": 5},
    ]
    db.insert_event.return_value = "new-uuid-123"
    db.get_daily_summaries.return_value = []
    return db


@pytest.fixture
def mock_embedding_service():
    """Mock embedding service that returns a zero vector."""
    svc = MagicMock()
    svc.embed_text.return_value = [0.0] * 384
    return svc


@pytest.fixture
def mock_config():
    """Minimal Config mock."""
    cfg = MagicMock()
    cfg.database.url = "postgresql://test:test@localhost:5432/test"
    cfg.frigate.url = "http://localhost:5000"
    cfg.llm_provider = "local"
    cfg.alerts.enabled = False
    return cfg
