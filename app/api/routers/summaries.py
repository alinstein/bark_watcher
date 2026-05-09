"""Daily summary endpoints."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..deps import require_token
from ..schemas import DailySummaryOut

router = APIRouter(prefix="/summaries", tags=["summaries"], dependencies=[Depends(require_token)])


def _db():
    from services.database import get_db

    return get_db()


@router.get("", response_model=list[DailySummaryOut])
def list_summaries(days: int = Query(default=14, ge=1, le=365)) -> list[DailySummaryOut]:
    rows = _db().get_daily_summaries(days=days)
    return [DailySummaryOut.from_row(r) for r in rows]


@router.get("/{target_date}", response_model=DailySummaryOut)
def get_summary(target_date: date) -> DailySummaryOut:
    row = _db().get_daily_summary(target_date)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Summary not found")
    return DailySummaryOut.from_row(row)


@router.post("/generate", status_code=status.HTTP_202_ACCEPTED)
def generate_summary(target_date: date | None = None) -> dict:
    """Trigger daily summary generation in a background thread."""
    import threading

    target = target_date or date.today()

    def _run():
        try:
            from daily_summary import run as run_summary  # type: ignore

            run_summary(target)
        except Exception as e:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).warning("Summary generation failed: %s", e)

    threading.Thread(target=_run, daemon=True).start()
    return {"status": "accepted", "date": target.isoformat()}
