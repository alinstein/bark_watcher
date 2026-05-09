"""Camera endpoints — list cameras and proxy snapshots from Frigate."""

from __future__ import annotations

import requests
from fastapi import APIRouter, Depends, HTTPException, Response, status

from ..deps import require_token
from ..schemas import CameraOut

router = APIRouter(prefix="/cameras", tags=["cameras"], dependencies=[Depends(require_token)])


def _frigate_url() -> str:
    from config import get_config

    return get_config().frigate.url


@router.get("", response_model=list[CameraOut])
def list_cameras() -> list[CameraOut]:
    from services.database import get_db

    base = _frigate_url()
    try:
        resp = requests.get(f"{base}/api/config", timeout=3)
        resp.raise_for_status()
        names = list(resp.json().get("cameras", {}).keys())
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Frigate unreachable: {e}",
        )

    try:
        counts = get_db().count_events_by_camera_today()
    except Exception:
        counts = {}

    return [
        CameraOut(name=n, events_today=counts.get(n, 0), snapshot_url=f"/api/v1/cameras/{n}/snapshot") for n in names
    ]


@router.get("/{name}/snapshot")
def camera_snapshot(name: str) -> Response:
    """Proxy the latest JPG from Frigate so the browser never hits Frigate directly."""
    if "/" in name or ".." in name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid camera name")
    try:
        r = requests.get(f"{_frigate_url()}/api/{name}/latest.jpg", timeout=3)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Frigate unreachable: {e}",
        )
    if r.status_code != 200:
        raise HTTPException(status_code=r.status_code, detail="Snapshot unavailable")
    return Response(
        content=r.content,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )
