"""Analytics endpoints — activity stats over time."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..deps import require_token
from ..schemas import StatBucket

router = APIRouter(prefix="/analytics", tags=["analytics"], dependencies=[Depends(require_token)])


def _db():
    from services.database import get_db

    return get_db()


@router.get("/stats", response_model=list[StatBucket])
def stats(days: int = Query(default=7, ge=1, le=90)) -> list[StatBucket]:
    rows = _db().get_activity_stats(days=days)
    return [StatBucket(date=r["date"], event_type=r["event_type"], count=int(r["count"])) for r in rows]
