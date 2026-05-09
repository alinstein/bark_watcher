"""
BarkWatcher FastAPI application.

Run locally:
    uv run uvicorn app.api.main:app --reload --port 8080

Or via the entrypoint:
    uv run python -m app.api.serve
"""

from __future__ import annotations

import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Make `app/` importable so `from services.foo import ...` keeps working,
# matching the pattern used by main.py and audio_listener.py.
_app_dir = str(Path(__file__).resolve().parent.parent)
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from services.logging_setup import setup_logging  # noqa: E402

setup_logging()
logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    from . import deps
    from .ws.mqtt_bridge import get_bridge

    if not deps.auth_enabled():
        logger.warning(
            "BARKWATCHER_API_TOKEN is unset — auth is DISABLED. "
            "Set the env var before exposing this service beyond localhost."
        )
    else:
        logger.info("Bearer-token auth enabled.")

    bridge = get_bridge()
    bridge.start()
    logger.info("BarkWatcher API ready at %s", API_PREFIX)
    try:
        yield
    finally:
        bridge.stop()
        logger.info("BarkWatcher API shutting down.")


def create_app() -> FastAPI:
    from . import deps
    from .routers import (
        alerts,
        analytics,
        cameras,
        chat,
        events,
        health,
        live_feed,
        summaries,
    )

    app = FastAPI(
        title="BarkWatcher API",
        version="0.1.0",
        description="REST + WebSocket interface to the BarkWatcher puppy monitoring stack.",
        lifespan=lifespan,
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=f"{API_PREFIX}/redoc",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )

    cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Liveness probes are unauthenticated; the rest of the routers below are guarded.
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(events.router, prefix=API_PREFIX)
    app.include_router(cameras.router, prefix=API_PREFIX)
    app.include_router(alerts.router, prefix=API_PREFIX)
    app.include_router(analytics.router, prefix=API_PREFIX)
    app.include_router(summaries.router, prefix=API_PREFIX)
    app.include_router(chat.router, prefix=API_PREFIX)
    app.include_router(live_feed.router, prefix=API_PREFIX)

    @app.get("/", tags=["root"])
    def root():
        return {
            "name": "BarkWatcher API",
            "version": "0.1.0",
            "docs": f"{API_PREFIX}/docs",
            "auth_enabled": deps.auth_enabled(),
        }

    return app


app = create_app()
