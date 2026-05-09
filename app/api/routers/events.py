"""Event endpoints."""

from __future__ import annotations

from datetime import date
from typing import Optional

import requests as http_requests
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response

from ..deps import require_token
from ..schemas import EventOut, PaginatedEvents

router = APIRouter(prefix="/events", tags=["events"], dependencies=[Depends(require_token)])


def _db():
    from services.database import get_db

    return get_db()


@router.get("", response_model=PaginatedEvents)
def list_events(
    target_date: date = Query(default_factory=date.today, alias="date"),
    event_type: Optional[str] = Query(default=None, alias="type"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> PaginatedEvents:
    db = _db()
    rows = db.get_events_by_date(target_date, event_type=event_type, limit=limit, offset=offset)
    total = db.count_events_by_date(target_date, event_type=event_type)
    return PaginatedEvents(
        items=[EventOut.from_row(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/recent", response_model=list[EventOut])
def recent_events(limit: int = Query(default=20, ge=1, le=100)) -> list[EventOut]:
    rows = _db().get_recent_events(limit=limit)
    return [EventOut.from_row(r) for r in rows]


@router.get("/{event_id}", response_model=EventOut)
def get_event(event_id: str) -> EventOut:
    row = _db().get_event_by_id(event_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    return EventOut.from_row(row)


@router.get("/{event_id}/snapshot")
def event_snapshot(event_id: str) -> Response:
    """Proxy the Frigate snapshot for a given event."""
    row = _db().get_event_by_id(event_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    meta = row.get("metadata") or {}
    if isinstance(meta, str):
        import json

        meta = json.loads(meta)

    frigate_id = meta.get("id")
    if not frigate_id or not meta.get("has_snapshot"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No snapshot available")

    from config import get_config

    frigate_url = get_config().frigate.url
    try:
        r = http_requests.get(
            f"{frigate_url}/api/events/{frigate_id}/snapshot.jpg",
            timeout=5,
        )
        r.raise_for_status()
        return Response(content=r.content, media_type="image/jpeg")
    except Exception:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Failed to fetch snapshot")
