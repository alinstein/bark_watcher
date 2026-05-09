# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

BarkWatcher is a local AI-powered puppy monitoring system. It connects to a Frigate NVR camera feed via MQTT, analyzes video frames with a Vision Language Model (VLM), stores events with vector embeddings in PostgreSQL, and exposes a Next.js web dashboard with a LangGraph conversational agent.

## Commands

**Dependency management uses `uv` (not pip/virtualenv):**
```bash
uv sync                          # Install all dependencies
uv run python app/services/mqtt_listener.py  # Start the event ingestion pipeline
uv run python app/daily_summary.py           # Generate today's summary
uv run python app/daily_summary.py 2026-03-24  # Specific date
uv run python scripts/simulate_event.py      # Simulate a Frigate MQTT event
uv run python scripts/camera_auth.py         # Test camera RTSP credentials
uv run ruff check app/                        # Lint
uv run ruff format app/                       # Format
uv run pytest app/                            # Run tests
```

**Docker stack:**
```bash
docker compose up -d postgres mqtt minio  # Start just infrastructure
docker compose up -d                       # Start everything
docker compose logs -f mqtt-listener       # Follow event pipeline logs
```

## Architecture

### Data Pipeline
```
Camera (RTSP) → mediamtx → Frigate (object detection) → MQTT broker
    → mqtt_listener.py → Frigate API (fetch snapshot)
    → VLM analysis (Qwen2.5-VL via vLLM)
    → EmbeddingService (all-MiniLM-L6-v2)
    → PostgreSQL/pgvector (events table with vector(384))
```

### Dashboard & Agent
```
Streamlit (app/main.py)
    → AssistantChat (LangGraph ReAct agent, app/agents/assistant.py)
        → 5 LangChain tools (app/tools/event_tools.py):
            search_video_history()   # cosine similarity via pgvector
            get_todays_activity()
            get_activity_stats()
            get_recent_alerts()
            compare_to_baseline()
        → PostgresSaver checkpoint (persistent conversation per thread_id)
```

### LLM Provider Switching
Change `llm_provider` in `config.yaml` (or set `LLM_PROVIDER` env var) to switch between:
- `local` — vLLM server at `VLLM_BASE_URL` (default, no API key needed)
- `gemini` — requires `GOOGLE_API_KEY`
- `claude` — requires `ANTHROPIC_API_KEY`

The abstraction lives in `app/services/llm_provider.py`. The VLM for snapshot analysis and the chat LLM both use the same provider.

## Configuration

`config.yaml` is the primary config file. It supports `${VAR:-default}` env var expansion. Key sections: `llm_provider`, `providers`, `embedding`, `database`, `frigate`, `alerts`, `dashboard`.

`camera.env` holds RTSP camera credentials (`CAMERA_HOST`, `CAMERA_USERNAME`, `CAMERA_PASSWORD`, `CAMERA_RTSP_PATH`). For Tapo cameras, these are the **Camera Account** credentials set in the Tapo app — not the TP-Link cloud account.

## Database Schema

Three tables in PostgreSQL (initialized via `docker/init.sql`):
- `events` — core table; has `embedding vector(384)` column with HNSW index for fast cosine similarity search
- `daily_summaries` — one row per date with activity score and highlight clips
- `alerts` — triggered behaviors (potty_posture, whining, barking) linked to events

## Infrastructure Notes

- **Frigate config**: `docker/frigate.yml` — controls camera input, detected objects (`dog`, `person`), NVIDIA hwaccel, snapshot/recording retention
- **MQTT**: `docker/mosquitto.conf` — password file lives at `/mosquitto/data/passwd` (volume-persisted); entrypoint recreates it on start with `rm -f` + `mosquitto_passwd -b -c`
- **Camera stream**: `camera-sim` service (ffmpeg 7.1) pulls from the real camera at `192.168.8.213` and re-streams to mediamtx (`rtsp://mediamtx:8554/puppy`) on the Docker bridge network
