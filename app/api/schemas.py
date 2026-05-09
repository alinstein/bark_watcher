"""Pydantic v2 response schemas for the API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class EventOut(BaseModel):
    id: str
    timestamp: datetime
    event_type: str
    description: Optional[str] = None
    confidence: Optional[float] = None
    duration_seconds: Optional[float] = None
    thumbnail_path: Optional[str] = None
    video_path: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict) -> "EventOut":
        meta = row.get("metadata") or {}
        if isinstance(meta, str):
            import json

            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        return cls(
            id=str(row["id"]),
            timestamp=row["timestamp"],
            event_type=row.get("event_type") or "unknown",
            description=row.get("description"),
            confidence=float(row["confidence"]) if row.get("confidence") is not None else None,
            duration_seconds=(float(row["duration_seconds"]) if row.get("duration_seconds") is not None else None),
            thumbnail_path=row.get("thumbnail_path"),
            video_path=row.get("video_path"),
            metadata=meta,
        )


class PaginatedEvents(BaseModel):
    items: list[EventOut]
    total: int
    limit: int
    offset: int


class CameraOut(BaseModel):
    name: str
    events_today: int
    snapshot_url: str


class AlertOut(BaseModel):
    id: str
    timestamp: datetime
    alert_type: str
    priority: str
    message: str
    event_id: Optional[str] = None
    acknowledged: bool = False

    @classmethod
    def from_row(cls, row: dict) -> "AlertOut":
        return cls(
            id=str(row["id"]),
            timestamp=row["timestamp"],
            alert_type=row.get("alert_type") or "unknown",
            priority=row.get("priority") or "info",
            message=row.get("message") or "",
            event_id=str(row["event_id"]) if row.get("event_id") else None,
            acknowledged=bool(row.get("acknowledged", False)),
        )


class StatBucket(BaseModel):
    date: date
    event_type: str
    count: int


class DailySummaryOut(BaseModel):
    date: date
    activity_score: float
    summary: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict) -> "DailySummaryOut":
        meta = row.get("metadata") or {}
        if isinstance(meta, str):
            import json

            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        return cls(
            date=row["date"],
            activity_score=float(row.get("activity_score") or 0),
            summary=row.get("summary"),
            metadata=meta,
        )
