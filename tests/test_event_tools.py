"""Tests for LangChain agent tools."""

import json
from datetime import datetime
from unittest.mock import patch


@patch("tools.event_tools.get_db")
def test_query_data_todays_activity_no_events(mock_get_db):
    mock_get_db.return_value.get_events_by_date.return_value = []
    from tools.event_tools import query_data

    result = query_data.invoke({"query_type": "todays_activity"})
    assert "No events" in result


@patch("tools.event_tools.get_db")
def test_query_data_todays_activity_with_events(mock_get_db):
    mock_get_db.return_value.get_events_by_date.return_value = [
        {"event_type": "dog", "timestamp": datetime.now(), "description": "Puppy sleeping"},
        {"event_type": "dog", "timestamp": datetime.now(), "description": "Puppy playing"},
    ]
    from tools.event_tools import query_data

    result = query_data.invoke({"query_type": "todays_activity"})
    parsed = json.loads(result)
    assert parsed["total_events"] == 2
    assert "dog" in parsed["events_by_type"]


@patch("tools.event_tools.get_db")
def test_query_data_alerts_none(mock_get_db):
    mock_get_db.return_value.get_unacknowledged_alerts.return_value = []
    from tools.event_tools import query_data

    result = query_data.invoke({"query_type": "alerts"})
    assert "No pending alerts" in result


@patch("tools.event_tools.get_db")
def test_query_data_activity_stats_empty(mock_get_db):
    mock_get_db.return_value.get_activity_stats.return_value = []
    from tools.event_tools import query_data

    result = query_data.invoke({"query_type": "activity_stats", "days": 7})
    assert "No events" in result


@patch("tools.event_tools.get_db")
def test_query_data_compare_to_baseline_no_data(mock_get_db):
    mock_get_db.return_value.get_events_by_date.return_value = []
    mock_get_db.return_value.get_activity_stats.return_value = []
    from tools.event_tools import query_data

    result = query_data.invoke({"query_type": "compare_to_baseline", "metric": "activity"})
    assert "Not enough" in result


@patch("tools.event_tools.get_embedding_service")
@patch("tools.event_tools.get_db")
def test_search_video_history_no_results(mock_get_db, mock_embed):
    mock_embed.return_value.embed_text.return_value = [0.0] * 384
    mock_get_db.return_value.search_events_by_embedding.return_value = []
    from tools.event_tools import search_video_history

    result = search_video_history.invoke({"query": "barking"})
    assert "No matching" in result
