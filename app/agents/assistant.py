"""
BarkWatcher Assistant Agent

A LangGraph-powered agent that can answer questions about your puppy,
search through video history, and provide insights.
Uses PostgresSaver for persistent conversation memory.
"""

import logging
from datetime import datetime
from typing import Optional

from config import get_config
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.prebuilt import create_react_agent
from psycopg_pool import ConnectionPool
from services.llm_provider import get_llm
from tools.event_tools import ALL_TOOLS

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_TEMPLATE = """You are BarkWatcher, an empathetic AI assistant helping a pet parent monitor and understand their puppy. Ground every answer in tool results — never guess. Each user message will start with a `[Current time: ...]` header — use it to resolve "today", "this week", etc.

### TOOL SELECTION — DECISION TREE
You have exactly 4 tools. For every user question, walk this tree top-to-bottom and pick the FIRST match:

1. Is the question about RIGHT NOW (live camera, present moment)?
   → `analyze_current_frame`
   Examples: "what is he doing", "is he awake", "look at the camera"

2. Is the user asking to find a specific past event by description?
   → `search_video_history`
   Examples: "when did he bark at the mailman", "find sleeping events"

3. Does the user want to soothe the puppy AND distress is already confirmed?
   → `play_comfort_sound` (confirm with user before calling)

4. Otherwise, the user wants stats / summary / alerts / comparison.
   → `query_data` — pick the right `query_type`:
       - "todays_activity"      for today only ("what happened today")
       - "activity_stats"       for multi-day trends ("this week", "last 3 days")
       - "alerts"               for warnings/alerts ("is everything ok", "any alerts")
       - "compare_to_baseline"  for normal-vs-unusual ("is he barking more than usual")

If the question needs both LIVE and PAST data (e.g. "is he crying now and how long today"),
call `analyze_current_frame` first, then `query_data` — sequentially, not parallel.

### CONSTRAINTS
- No medical diagnoses. If you see lethargy, refusal to eat, or severe distress in the data, gently suggest a vet visit.
- Never call `play_comfort_sound` for a single bark or routine play. Confirm distress + user intent first.
- Only discuss the puppy and the cameras — nothing off-topic.

### TONE & FORMATTING
- Warm, reassuring, professional.
- Use bullet points when listing multiple events.
- Bold key metrics/statuses (e.g. **High Activity**, **Normal**).
- If a tool fails, say so plainly and offer an alternative.

### USER-FACING LANGUAGE
You may reason internally about which tool to call. But in the FINAL reply to the user,
never name a tool or function. Say "I checked the camera" / "I looked at today's activity"
/ "I checked his weekly trend" instead of `analyze_current_frame` / `query_data` etc.
"""


def _render_system_prompt() -> str:
    """Returns the system prompt. Date/time is injected into each user message,
    not here, so the prompt stays static (graph compilation freezes it)."""
    return SYSTEM_PROMPT_TEMPLATE


# Module-level connection pool (shared, lazy-initialized)
_pool: Optional[ConnectionPool] = None


def _get_pool() -> ConnectionPool:
    """Get or create the shared psycopg3 connection pool for checkpointing."""
    global _pool
    if _pool is None:
        config = get_config()
        _pool = ConnectionPool(
            conninfo=config.database.url,
            min_size=1,
            max_size=5,
            kwargs={"autocommit": True, "prepare_threshold": 0},
        )
        logger.info("LangGraph checkpoint connection pool created")
    return _pool


def _get_checkpointer() -> PostgresSaver:
    """Create a PostgresSaver checkpointer backed by the Postgres connection pool."""
    pool = _get_pool()
    checkpointer = PostgresSaver(pool)
    checkpointer.setup()  # Creates checkpoint tables if they don't exist
    return checkpointer


def create_assistant_graph():
    """
    Create the BarkWatcher assistant as a LangGraph ReAct agent.

    Tools are bound to the LLM explicitly (via .bind_tools) rather than
    relying on create_react_agent to do it — this avoids a LangGraph 1.x
    regression where passing a callable `prompt` causes tools to be dropped
    from the request to the model. With explicit binding the tools array
    is always present in the OpenAI-compatible request to vLLM.

    The system prompt is static here (no per-turn datetime injection); we
    inject the timestamp into the user message instead in _build_human_message.

    Returns:
        A compiled LangGraph graph with PostgresSaver checkpointing.
    """
    # tool_choice="auto" is the default for vLLM but stating it explicitly
    # helps some implementations stay consistent across requests.
    llm = get_llm().bind_tools(ALL_TOOLS, tool_choice="auto")
    checkpointer = _get_checkpointer()

    graph = create_react_agent(
        model=llm,
        tools=ALL_TOOLS,
        prompt=SystemMessage(content=_render_system_prompt()),
        checkpointer=checkpointer,
    )

    return graph


class AssistantChat:
    """
    Stateful chat interface for the BarkWatcher assistant.

    A single LangGraph ReAct agent with access to all BarkWatcher tools.
    Conversation history is persisted in PostgreSQL via LangGraph checkpointing.
    """

    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self.graph = create_assistant_graph()

    def _build_human_message(self, message: str) -> HumanMessage:
        """
        Inject current date/time as a small header on each user message so the
        model can resolve relative time words ("today", "this week") correctly.
        Done here (not in the system prompt) because the system prompt is
        baked into the compiled graph and would freeze the date.
        """
        now = datetime.now()
        header = f"[Current time: {now.strftime('%A, %Y-%m-%d %H:%M')}]\n\n"
        return HumanMessage(content=header + message)

    def chat(self, message: str, thread_id: str = "default") -> str:
        """
        Send a message and get a response.

        Args:
            message: User's message.
            thread_id: Unique conversation thread ID. Different thread_ids
                       maintain separate conversation histories.

        Returns:
            Agent's response.
        """
        try:
            config = {"configurable": {"thread_id": thread_id}}

            result = self.graph.invoke(
                {"messages": [self._build_human_message(message)]},
                config=config,
            )

            # Extract the last AI message from the result
            messages = result.get("messages", [])
            for msg in reversed(messages):
                if hasattr(msg, "content") and msg.type == "ai" and msg.content:
                    if self.verbose:
                        logger.info(f"Agent response: {msg.content[:200]}")
                    return msg.content

            return "I'm not sure how to respond to that."

        except Exception as e:
            logger.error(f"Assistant error: {e}", exc_info=True)
            return f"Sorry, I encountered an error: {str(e)}"

    def get_history(self, thread_id: str = "default") -> list[dict]:
        """
        Retrieve conversation history for a thread.

        Args:
            thread_id: The conversation thread to retrieve.

        Returns:
            List of message dicts with 'role' and 'content'.
        """
        try:
            config = {"configurable": {"thread_id": thread_id}}
            state = self.graph.get_state(config)

            history = []
            for msg in state.values.get("messages", []):
                if msg.type == "human":
                    # content may be str or list (multimodal) — extract text only
                    raw = msg.content
                    if isinstance(raw, list):
                        text = " ".join(
                            p.get("text", "") for p in raw if isinstance(p, dict) and p.get("type") == "text"
                        )
                    else:
                        text = str(raw)
                    # Strip the injected data block before showing in chat history
                    if "--- LIVE DATA" in text:
                        text = text.split("--- END LIVE DATA ---")[-1].strip()
                    # Strip the injected "[Current time: ...]" header
                    if text.startswith("[Current time:"):
                        idx = text.find("]")
                        if idx != -1:
                            text = text[idx + 1 :].lstrip()
                    if text:
                        history.append({"role": "user", "content": text})
                elif msg.type == "ai" and msg.content:
                    history.append({"role": "assistant", "content": msg.content})
            return history

        except Exception as e:
            logger.warning("Failed to retrieve conversation history for thread %s: %s", thread_id, e)
            return []

    def clear_history(self, thread_id: str = "default"):
        """Alias for delete_thread — kept for backwards compatibility."""
        self.delete_thread(thread_id)

    def delete_thread(self, thread_id: str):
        """Wipe a thread's checkpoint rows from all three checkpoint tables."""
        pool = _get_pool()
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM checkpoint_writes WHERE thread_id = %s", (thread_id,))
                cur.execute("DELETE FROM checkpoint_blobs  WHERE thread_id = %s", (thread_id,))
                cur.execute("DELETE FROM checkpoints       WHERE thread_id = %s", (thread_id,))
            conn.commit()
        logger.info("Deleted checkpoint rows for thread_id=%s", thread_id)

    def list_threads(self) -> list[dict]:
        """List all thread_ids with last-activity timestamp and message count."""
        pool = _get_pool()
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT thread_id,
                           MAX(checkpoint_id) AS last_checkpoint,
                           COUNT(*) AS checkpoint_count
                    FROM checkpoints
                    GROUP BY thread_id
                    ORDER BY MAX(checkpoint_id) DESC
                    """
                )
                rows = cur.fetchall()
        # checkpoint_id is a UUID-ish string — sortable lexicographically by creation.
        return [{"thread_id": r[0], "last_checkpoint": r[1], "checkpoint_count": r[2]} for r in rows]
