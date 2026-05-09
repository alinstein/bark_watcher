"""Shared FastAPI dependencies: auth, DB access, settings."""

from __future__ import annotations

import os
import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

# Token is read once at import time. Restart the API to rotate.
_API_TOKEN = os.getenv("BARKWATCHER_API_TOKEN", "").strip()


def require_token(authorization: Annotated[str | None, Header()] = None) -> None:
    """Bearer token auth. If BARKWATCHER_API_TOKEN is unset, auth is disabled
    (useful for local dev) — but a warning is logged on startup."""
    if not _API_TOKEN:
        return  # auth disabled

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    provided = authorization.split(" ", 1)[1].strip()
    if not secrets.compare_digest(provided, _API_TOKEN):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def auth_enabled() -> bool:
    return bool(_API_TOKEN)


def get_database():
    """Yield the shared DatabaseService instance."""
    from services.database import get_db

    return get_db()


DBDep = Annotated[object, Depends(get_database)]
AuthDep = Annotated[None, Depends(require_token)]
