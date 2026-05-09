"""Tests for DatabaseService methods (mocked cursor)."""

from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def db_service():
    """Create a DatabaseService with a mocked connection pool."""
    with patch("services.database.get_config") as mock_cfg:
        mock_cfg.return_value.database.url = "postgresql://test:test@localhost/test"
        from services.database import DatabaseService

        svc = DatabaseService(connection_url="postgresql://test:test@localhost/test")
        # Inject a mocked pool so no real DB is needed
        mock_pool = MagicMock()
        mock_pool.closed = False  # prevent _get_pool from recreating
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__ = lambda self: mock_cursor
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        svc._pool = mock_pool
        svc._mock_cursor = mock_cursor  # expose for assertions
        yield svc


class TestInsertEvent:
    def test_returns_uuid(self, db_service):
        db_service._mock_cursor.fetchone.return_value = ("uuid-123",)
        result = db_service.insert_event(
            event_type="dog",
            description="Puppy playing",
            confidence=0.9,
        )
        assert result == "uuid-123"
        db_service._mock_cursor.execute.assert_called_once()

    def test_passes_embedding(self, db_service):
        db_service._mock_cursor.fetchone.return_value = ("uuid-456",)
        embedding = [0.1] * 384
        db_service.insert_event(
            event_type="dog",
            description="test",
            embedding=embedding,
        )
        call_args = db_service._mock_cursor.execute.call_args
        assert embedding in call_args[0][1]


class TestGetRecentEvents:
    def test_returns_list_of_dicts(self, db_service):
        db_service._mock_cursor.fetchall.return_value = [
            {"id": "1", "event_type": "dog", "timestamp": datetime.now()},
        ]
        result = db_service.get_recent_events(limit=5)
        assert len(result) == 1
        assert result[0]["event_type"] == "dog"


class TestGetDailySummaries:
    def test_returns_empty_list(self, db_service):
        db_service._mock_cursor.fetchall.return_value = []
        result = db_service.get_daily_summaries(days=7)
        assert result == []


class TestGetDailySummary:
    def test_returns_none_when_missing(self, db_service):
        db_service._mock_cursor.fetchone.return_value = None
        result = db_service.get_daily_summary(date.today())
        assert result is None


class TestInsertAlert:
    def test_returns_alert_id(self, db_service):
        db_service._mock_cursor.fetchone.return_value = ("alert-789",)
        result = db_service.insert_alert(
            alert_type="barking",
            priority="warning",
            message="Puppy is barking",
        )
        assert result == "alert-789"


class TestAcknowledgeAlert:
    def test_returns_true_when_updated(self, db_service):
        db_service._mock_cursor.rowcount = 1
        assert db_service.acknowledge_alert("alert-789") is True

    def test_returns_false_when_missing(self, db_service):
        db_service._mock_cursor.rowcount = 0
        assert db_service.acknowledge_alert("nonexistent") is False
