"""Uvicorn entrypoint: `uv run python -m app.api.serve`."""

from __future__ import annotations

import os


def main() -> None:
    import uvicorn

    host = os.getenv("API_HOST", "0.0.0.0")
    port = int(os.getenv("API_PORT", "8080"))
    reload = os.getenv("API_RELOAD", "false").lower() == "true"

    uvicorn.run(
        "app.api.main:app",
        host=host,
        port=port,
        reload=reload,
        log_level=os.getenv("API_LOG_LEVEL", "info"),
    )


if __name__ == "__main__":
    main()
