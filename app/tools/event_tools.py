"""
LangChain Agent Tools

Custom tools for the BarkWatcher agent to query events,
search video history, and interact with the system.

Surface: 4 tools exposed to the LLM (small models route better with fewer choices):
  - query_data: 4 read-only DB lookups behind one query_type enum
  - search_video_history: semantic search of past events
  - analyze_current_frame: live VLM look at the camera
  - play_comfort_sound: trigger host-side speaker
"""

import json
from datetime import date
from typing import Literal

from langchain_core.tools import tool
from services.database import get_db
from services.embedding import get_embedding_service

# ── Internal helpers (not exposed as tools) ───────────────────────────────────


def _today_activity() -> str:
    """Today's events grouped by event_type with timestamps."""
    db = get_db()
    today = date.today()
    events = db.get_events_by_date(today)
    if not events:
        return "No events recorded today yet."
    by_type: dict = {}
    for event in events:
        etype = event.get("event_type", "unknown")
        by_type.setdefault(etype, []).append(
            {
                "time": event["timestamp"].strftime("%H:%M") if event.get("timestamp") else None,
                "description": event.get("description"),
            }
        )
    return json.dumps(
        {"date": today.isoformat(), "total_events": len(events), "events_by_type": by_type},
        indent=2,
    )


def _activity_stats(days: int) -> str:
    """Per-day, per-type event counts for the past `days` days."""
    db = get_db()
    stats = db.get_activity_stats(days=days)
    if not stats:
        return f"No events recorded in the past {days} days."
    by_date: dict = {}
    for row in stats:
        date_str = row["date"].isoformat() if row.get("date") else "unknown"
        by_date.setdefault(date_str, {})[row.get("event_type", "unknown")] = row.get("count", 0)
    return json.dumps(by_date, indent=2)


def _recent_alerts() -> str:
    """Unacknowledged alerts ordered by priority."""
    db = get_db()
    alerts = db.get_unacknowledged_alerts()
    if not alerts:
        return "No pending alerts. Everything looks good!"
    formatted = [
        {
            "id": str(a.get("id")),
            "priority": a.get("priority"),
            "type": a.get("alert_type"),
            "message": a.get("message"),
            "timestamp": a["timestamp"].isoformat() if a.get("timestamp") else None,
        }
        for a in alerts
    ]
    return json.dumps(formatted, indent=2)


def _compare_to_baseline(metric: str) -> str:
    """Today's count of `metric` vs the 6-day average, with status + percent diff."""
    db = get_db()
    today = date.today()
    today_events = db.get_events_by_date(today)
    if metric == "activity":
        today_count = len(today_events)
    else:
        today_count = len([e for e in today_events if e.get("event_type") == metric])

    stats = db.get_activity_stats(days=7)
    daily_counts: dict = {}
    for row in stats:
        date_str = row["date"].isoformat() if row.get("date") else None
        if date_str and date_str != today.isoformat():
            if metric == "activity" or row.get("event_type") == metric:
                daily_counts[date_str] = daily_counts.get(date_str, 0) + row.get("count", 0)

    if not daily_counts:
        return f"Not enough historical data to compare {metric}."

    avg = sum(daily_counts.values()) / len(daily_counts)
    diff_pct = ((today_count - avg) / avg * 100) if avg > 0 else 0
    return json.dumps(
        {
            "metric": metric,
            "today_count": today_count,
            "weekly_average": round(avg, 1),
            "difference_percent": round(diff_pct, 1),
            "status": "normal" if abs(diff_pct) < 30 else ("high" if diff_pct > 0 else "low"),
        },
        indent=2,
    )


# ── Tools exposed to the LLM ──────────────────────────────────────────────────


@tool
def query_data(
    query_type: Literal["todays_activity", "activity_stats", "alerts", "compare_to_baseline"],
    days: int = 7,
    metric: str = "activity",
) -> str:
    """
    One-stop read-only data lookup. Pick `query_type` based on the question.

    query_type options:
      - "todays_activity"   → today's events grouped by type with timestamps.
                              Use for: "what happened today", "how has he been today".
      - "activity_stats"    → per-day, per-type counts over `days` days.
                              Use for: "this week", "last 3 days", "how much did he bark this week".
                              Set `days` (default 7).
      - "alerts"            → unacknowledged system alerts by priority.
                              Use for: "any alerts", "is everything okay", "any warnings".
      - "compare_to_baseline" → today's count of `metric` vs 6-day average + status.
                              Use for: "is he barking more than usual", "is this normal today".
                              Set `metric` to one of: "activity", "bark", "whine", "howl", "dog", "person".

    Don't use for: live camera (use analyze_current_frame), specific event search
                   by description (use search_video_history).

    Args:
        query_type: Which data to fetch. Required.
        days: Only used when query_type="activity_stats". Default 7.
        metric: Only used when query_type="compare_to_baseline". Default "activity".
    """
    try:
        if query_type == "todays_activity":
            return _today_activity()
        if query_type == "activity_stats":
            return _activity_stats(days)
        if query_type == "alerts":
            return _recent_alerts()
        if query_type == "compare_to_baseline":
            return _compare_to_baseline(metric)
        return f"Unknown query_type: {query_type}"
    except Exception as e:
        return f"Error querying data ({query_type}): {e}"


@tool
def search_video_history(query: str, limit: int = 5) -> str:
    """
    Returns up to `limit` past events that semantically match `query`,
    each with timestamp, event_type, and description. Uses pgvector cosine similarity.

    Use for: finding specific past behaviors by description
             ("when did he bark at the mailman", "find sleeping events").
    Don't use for: aggregate stats / today's summary / alerts / "is X normal"
                   — use query_data for those.

    Args:
        query: Natural language description of what to find.
        limit: Max results to return (default 5).
    """
    try:
        embedding_service = get_embedding_service()
        db = get_db()

        # Generate embedding for query
        query_embedding = embedding_service.embed_text(query)

        # Search database
        results = db.search_events_by_embedding(
            query_embedding=query_embedding,
            limit=limit,
            threshold=0.5,
        )

        if not results:
            return "No matching events found."

        # Format results
        formatted = []
        for event in results:
            formatted.append(
                {
                    "timestamp": event["timestamp"].isoformat() if event.get("timestamp") else None,
                    "type": event.get("event_type"),
                    "description": event.get("description"),
                    "similarity": round(event.get("similarity", 0), 3),
                }
            )

        return json.dumps(formatted, indent=2)

    except Exception as e:
        return f"Error searching events: {str(e)}"


@tool
def analyze_current_frame(question: str = "What is the puppy doing right now?") -> str:
    """
    Returns a VLM-generated description of what is visible RIGHT NOW on the live camera.
    Captures one fresh snapshot from Frigate and runs it through the vision model.

    Use for: present-moment questions ("what is he doing now", "is he awake",
             "is anyone in the room", "look at the camera").
    Don't use for: anything about the past, even "5 minutes ago" — use search_video_history
                   or query_data for any historical question.

    Args:
        question: Specific visual question to answer. Be concrete
                  (e.g. "Is the puppy lying down or standing?").
    """
    try:
        import base64

        import requests as req
        from config import get_config
        from langchain_core.messages import HumanMessage
        from services.llm_provider import get_llm

        config = get_config()

        # Get camera list from Frigate
        resp = req.get(f"{config.frigate.url}/api/config", timeout=5)
        if resp.status_code != 200:
            return "Camera system not reachable — is Frigate running?"

        cameras = list(resp.json().get("cameras", {}).keys())
        if not cameras:
            return "No cameras configured in Frigate."

        results = []
        for cam in cameras:
            snap = req.get(f"{config.frigate.url}/api/{cam}/latest.jpg", timeout=5)
            if snap.status_code != 200:
                results.append(f"{cam}: snapshot unavailable")
                continue

            img_b64 = base64.b64encode(snap.content).decode("utf-8")

            llm = get_llm()
            response = llm.invoke(
                [
                    HumanMessage(
                        content=[
                            {"type": "text", "text": f"Camera: {cam}. {question}"},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
                            },
                        ]
                    )
                ]
            )
            results.append(f"[{cam}] {response.content}")

        return "\n\n".join(results)

    except Exception as e:
        return f"Error analyzing current frame: {str(e)}"


@tool
def play_comfort_sound(sound: str = "calm_voice", reason: str = "") -> str:
    """
    Triggers the host-side Bluetooth speaker to play one comfort sound.
    Returns a confirmation or error string. Subject to a 60s cooldown across all calls.

    Use for: ONLY when the user has explicitly asked you to soothe the puppy AND
             you have verified active distress (persistent whining/howling/barking)
             via another tool in the same conversation.
    Don't use for: a single bark, normal play, or on the user's first turn before
                   verifying distress. Always confirm with the user before calling.

    Args:
        sound: Sound name. Must be one of: "calm_voice", "white_noise", "heartbeat".
        reason: One-sentence justification for the system log.
    """
    try:
        from services.comfort_player import play_comfort_sound as _play

        ok = _play(sound=sound, reason=reason or "agent-initiated")
        if ok:
            return f"Comfort sound '{sound}' queued for playback."
        return "Comfort player skipped the request (disabled, in cooldown, or MQTT unavailable)."
    except Exception as e:
        return f"Failed to queue comfort sound: {e}"


# Export all tools (4 — kept small to help small models route correctly)
ALL_TOOLS = [
    query_data,
    search_video_history,
    analyze_current_frame,
    play_comfort_sound,
]
