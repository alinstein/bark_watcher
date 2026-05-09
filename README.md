# BarkWatcher

A local AI-powered puppy monitoring system with intelligent video analysis, audio classification, behavior detection, and a conversational dashboard agent.

## Features

- 24/7 video recording and object detection via Frigate NVR
- Natural language video history search (RAG with pgvector)
- Audio classification — detects barking, whining, and other vocalizations
- Calming agent — plays comfort sounds in response to detected distress
- LangGraph-powered conversational assistant with persistent memory
- Behavior tracking and intelligent alerts (potty posture, barking, whining)
- Daily activity summaries with highlight clips
- Next.js web dashboard with real-time WebSocket updates
- Telegram notifications for alerts

## Tech Stack

| Layer | Technology |
|---|---|
| NVR | Frigate (also handles audio classification) |
| Object detection | Frigate (YOLOv9 ONNX, NVIDIA hwaccel for decode) |
| Audio classification | Frigate's built-in AST (bark / whimper / growl / howl) |
| VLM / chat LLM | vLLM (local, Qwen2.5-VL) or Gemini / Claude (API) |
| Embeddings | `all-MiniLM-L6-v2` via sentence-transformers |
| Vector DB | PostgreSQL + pgvector (HNSW index) |
| Agent framework | LangGraph ReAct + LangChain tools |
| Backend API | FastAPI with WebSocket support |
| Dashboard | Next.js 15 + Tailwind CSS |
| Message bus | MQTT (Mosquitto) |
| Container | Docker Compose |

## Architecture

### Service Inventory

Every service runs as its own container on a shared Docker network. Only `web` (3000) and `api` (8080) are published; everything else is internal.

| Service           | Image / base                    | Purpose                                                  |
|-------------------|---------------------------------|----------------------------------------------------------|
| `postgres`        | `pgvector/pgvector:pg16`        | Events, alerts, summaries, LangGraph checkpoints         |
| `mqtt`            | `eclipse-mosquitto:2`           | Frigate event bus + internal `barkwatcher/*` topics      |
| `frigate`         | custom (`Dockerfile.frigate`)   | YOLOv9 object detection + AST audio classification (GPU) |
| `vllm`            | `vllm/vllm-openai`              | Qwen2.5-VL-7B (AWQ) — OpenAI-compatible API              |
| `mqtt-listener`   | custom (`Dockerfile.listener`)  | Frigate → VLM → pgvector pipeline + audio bridge         |
| `calming-agent`   | same image as listener          | Sustained-distress state machine + Telegram escalation   |
| `api`             | custom (`Dockerfile.api`)       | FastAPI REST + WebSocket + SSE chat                      |
| `web`             | custom (`Dockerfile.web`)       | Next.js 15 dashboard (standalone build)                  |
| `ofelia`          | `mcuadros/ofelia`               | Cron-in-Docker — runs the daily summary at 20:00         |

### Vision Pipeline

```
Camera (RTSP, direct) → Frigate (YOLOv9 ONNX, NVIDIA hwaccel decode)
    → MQTT topic frigate/events
    → mqtt_listener.py
        ├─ filter type == "end" (full duration available)
        ├─ TTL dedup set (5-min window) for at-least-once MQTT delivery
        ├─ ThreadPoolExecutor(4) so the paho loop stays warm during slow VLM calls
        ├─ fetch snapshot from Frigate API (3-attempt retry, exponential backoff)
        ├─ VLM analysis (Qwen2.5-VL via vLLM, OpenAI-compatible chat/completions)
        ├─ EmbeddingService (all-MiniLM-L6-v2, CPU, 384-dim — kept local so the
        │  embedding space stays stable across LLM provider switches)
        └─ insert event row + alert rule evaluation
    → PostgreSQL/pgvector (events table, HNSW index on embedding vector(384))
    → MQTTBridge (in api/) fans the same event out via WebSocket to the browser
```

### Audio Pipeline

Audio runs *inside Frigate* (no separate classifier container). `mqtt-listener` is a thin bridge that translates Frigate's per-label ON/OFF state topics into the internal canonical `barkwatcher/audio/events` shape.

```
Camera audio → Frigate (AST: bark / whimper_(dog) / growling / howl)
    → MQTT: frigate/<cam>/audio/<label>  ON | OFF  (retained)
    → mqtt_listener.py (audio bridge)
        ├─ on OFF→ON: parse topic, translate label
        │   (whimper_(dog) → whine, growling → bark, ...)
        ├─ republish to barkwatcher/audio/events
        └─ _AudioHandler:
            ├─ 5-second per-type cooldown (defensive against state-flap)
            ├─ embed + insert event (metadata.source = "audio")
            └─ BehaviorTracker.record(event_type)
    → BehaviorTracker (per-type sliding window + cooldown, rules in config.yaml)
        └─ sustained hit → insert sustained_<type> alert
                        → publish barkwatcher/calming/trigger (QoS 1)
    → calming_agent (separate container)
        IDLE → ACTIVE on trigger; plays rotating owner-voice sounds via
        barkwatcher/comfort/play; resets a silence timer on every audio event;
        IDLE on calm; COOLDOWN + Telegram escalation on max_session_seconds
    → comfort_player_host.py (host-side, BlueZ → Bluetooth speaker)
        Audio hardware lives on the host, not the container.
```

### Dashboard & Agent (RAG)

A single LangGraph ReAct agent with all BarkWatcher tools — no supervisor / router. With well-described tools a modern tool-calling LLM routes reliably on its own; a supervisor would add an extra LLM hop per turn.

```
Next.js (web/) ←WebSocket /ws/events──→ FastAPI (app/api/, MQTTBridge → WS hub)
                ←SSE /chat/stream─────→ AssistantChat
                                         → LangGraph ReAct agent
                                            Tools (app/tools/event_tools.py):
                                              analyze_current_frame
                                              search_video_history  (pgvector cosine)
                                              get_todays_activity
                                              get_activity_stats
                                              get_recent_alerts
                                              compare_to_baseline
                                         → PostgresSaver checkpoint
                                           (persistent conversation per thread_id;
                                            survives server restart)
```

**RAG path.** `search_video_history(query)` embeds the query with the same MiniLM-L6 model, runs `ORDER BY embedding <=> $query LIMIT k` over the `events` table (cosine via the `vector_cosine_ops` HNSW index), thresholds at similarity ≥ 0.5. This is the *"find the clip where he was whining last night"* superpower.

### Sustained Behavior Tracking

Discrete audio detections are converted into *"puppy has been barking for 4 minutes"* alerts via a per-event-type sliding window. Rules in [config.yaml](config.yaml) under `sustained_rules:`:

```yaml
sustained_rules:
  - event_type: bark
    window_seconds: 300
    min_count: 6
    cooldown_seconds: 300
    priority: warning
  # ... whine, howl
```

The same list is the **single source of truth** for what counts as agitation: the calming agent's agitation-type set is derived from it, so adding a new rule type automatically extends both the trigger and the silence-timer logic.

## Quick Start

```bash
# 1. Copy environment template and configure
cp .env.example .env
# Edit .env with your API keys / camera credentials

# 2. Configure camera credentials
# Edit camera.env with CAMERA_HOST, CAMERA_USERNAME, CAMERA_PASSWORD, CAMERA_RTSP_PATH
# (Tapo cameras: use Camera Account credentials from the Tapo app, not your TP-Link account)

# 3. Start infrastructure
docker compose up -d postgres mqtt

# 4. Install Python dependencies
uv sync

# 5. Start the event ingestion pipeline
uv run python app/services/mqtt_listener.py

# 6. Start the FastAPI backend
uv run python -m app.api.serve

# 7. Start the Next.js dashboard
cd web && npm install && npm run dev
```

To start everything at once:

```bash
docker compose up -d
```

## Configuration

`config.yaml` is the primary config file and supports `${VAR:-default}` env var expansion.

### Switching LLM providers

```yaml
llm_provider: "local"   # Options: local | gemini | claude
```

| Provider | Requirement |
|---|---|
| `local` | vLLM server running at `VLLM_BASE_URL` |
| `gemini` | `GOOGLE_API_KEY` env var |
| `claude` | `ANTHROPIC_API_KEY` env var |

The provider switch applies to both the VLM snapshot analysis and the conversational agent. The abstraction lives in [app/services/llm_provider.py](app/services/llm_provider.py).

## Development

### Lint & Format

Ruff handles both linting and formatting. Config lives in [pyproject.toml](pyproject.toml) (`[tool.ruff]`).

```bash
uv run ruff check app/                  # Lint
uv run ruff check --fix app/            # Lint + auto-fix
uv run ruff format app/                 # Format
```

### Pre-commit hooks

Pre-commit runs ruff (lint + format), trims trailing whitespace, and blocks accidental large files on every `git commit`. Install once per clone:

```bash
uv sync                                 # Pulls in pre-commit (dev dep)
uv run pre-commit install               # Wires hooks into .git/hooks
```

After that, `git commit` auto-runs the hooks. To run them on the whole repo without committing:

```bash
uv run pre-commit run --all-files
```

Config lives in [.pre-commit-config.yaml](.pre-commit-config.yaml).

### Tests

```bash
uv run pytest tests/                         # Run all tests
uv run pytest tests/ -v                      # Verbose: show each test name
uv run pytest tests/ -x                      # Stop at first failure
uv run pytest tests/test_calming_agent.py    # Single file
uv run pytest tests/ -k calming              # Match by name pattern
```

### Useful one-offs

```bash
uv run python scripts/simulate_event.py       # Simulate a Frigate MQTT event
uv run python scripts/camera_auth.py          # Test camera RTSP credentials
uv run python app/daily_summary.py            # Generate today's summary
uv run python app/daily_summary.py 2026-03-24 # Summary for a specific date
```

## Project Structure

```
barkwatcher/
├── app/
│   ├── agents/             # LangGraph ReAct assistant
│   ├── api/                # FastAPI backend + WebSocket server
│   ├── services/
│   │   ├── mqtt_listener.py      # Frigate event + audio ingestion (vision VLM, audio bridge)
│   │   ├── calming_agent.py      # Sustained-distress response (state machine + Telegram)
│   │   ├── comfort_player.py     # Publishes to barkwatcher/comfort/play
│   │   ├── behavior_tracker.py   # Sliding-window sustained-event detector
│   │   ├── llm_provider.py       # LLM abstraction (local/gemini/claude)
│   │   ├── embedding.py          # Sentence-transformer embeddings
│   │   └── database.py           # PostgreSQL + pgvector helpers
│   ├── tools/              # LangChain tools for the agent
│   ├── daily_summary.py    # Daily summary generator
│   └── config.py           # Config loader
├── web/                    # Next.js 15 dashboard
│   └── src/
│       ├── app/            # Next.js App Router pages
│       ├── components/     # UI components
│       ├── hooks/          # React hooks
│       └── lib/            # Shared utilities
├── scripts/                # Dev / debug utilities
├── docker/
│   ├── frigate.yml         # Frigate NVR config
│   ├── mosquitto.conf      # MQTT broker config
│   └── init.sql            # PostgreSQL schema
├── sounds/                 # Comfort audio files
├── tests/                  # Pytest test suite
├── docker-compose.yml
├── config.yaml             # Main application config
├── camera.env              # RTSP camera credentials (gitignored)
└── pyproject.toml          # Python deps managed by uv
```

## Database Schema

Three tables initialized via [docker/init.sql](docker/init.sql):

- `events` — core table; `embedding vector(384)` column with HNSW index for fast cosine similarity search
- `daily_summaries` — one row per date with activity score and highlight clips
- `alerts` — triggered behaviors (`potty_posture`, `whining`, `barking`) linked to events

## Hardware Requirements

- NVIDIA GPU with 8 GB+ VRAM (for local vLLM inference — not required when using Gemini/Claude)
- RTSP-compatible camera
- 500 GB+ storage recommended for video history
