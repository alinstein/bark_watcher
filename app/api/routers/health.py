"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/health", tags=["health"])


class HealthResponse(BaseModel):
    status: str
    services: dict[str, bool]
    auth_enabled: bool


def _check_db() -> bool:
    try:
        from services.database import get_db

        with get_db().get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                return cur.fetchone()[0] == 1
    except Exception:
        return False


def _check_frigate() -> bool:
    try:
        import requests
        from config import get_config

        r = requests.get(f"{get_config().frigate.url}/api/version", timeout=2)
        return r.status_code == 200
    except Exception:
        return False


def _check_llm() -> bool:
    """Lightweight LLM check — pings the provider's health endpoint instead of invoking a prompt."""
    try:
        import urllib.request

        from config import get_config

        cfg = get_config()
        provider = cfg.get_current_provider()
        if provider.type == "vllm" and provider.base_url:
            # base_url is e.g. http://vllm:8000/v1 — health is at /health
            base = provider.base_url.rstrip("/").rsplit("/v1", 1)[0]
            urllib.request.urlopen(f"{base}/health", timeout=3)
            return True
        elif provider.type in ("google", "anthropic", "claude"):
            return bool(provider.api_key)
        return False
    except Exception:
        return False


@router.get("", response_model=HealthResponse)
def health() -> HealthResponse:
    from .. import deps

    services = {
        "database": _check_db(),
        "frigate": _check_frigate(),
        "llm": _check_llm(),
    }
    overall = "ok" if all(services.values()) else "degraded"
    return HealthResponse(status=overall, services=services, auth_enabled=deps.auth_enabled())


@router.get("/live")
def liveness() -> dict[str, str]:
    """Cheap liveness probe — never touches dependencies."""
    return {"status": "alive"}
