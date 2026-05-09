"""Alert endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..deps import require_token
from ..schemas import AlertOut

router = APIRouter(prefix="/alerts", tags=["alerts"], dependencies=[Depends(require_token)])


def _db():
    from services.database import get_db

    return get_db()


@router.get("/recent", response_model=list[AlertOut])
def recent_alerts(limit: int = Query(default=50, ge=1, le=200)) -> list[AlertOut]:
    rows = _db().get_recent_alerts(limit=limit)
    return [AlertOut.from_row(r) for r in rows]


@router.post("/{alert_id}/acknowledge", status_code=status.HTTP_204_NO_CONTENT)
def acknowledge(alert_id: str) -> None:
    if not _db().acknowledge_alert(alert_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
