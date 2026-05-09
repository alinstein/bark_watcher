"""Chat endpoints — sync POST and SSE token streaming."""

from __future__ import annotations

import asyncio
import json
import logging
from functools import lru_cache
from typing import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..deps import require_token

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(require_token)])


# ── lazy assistant ─────────────────────────────────────────────


@lru_cache(maxsize=1)
def _get_assistant():
    from agents.assistant import AssistantChat

    return AssistantChat()


# ── schemas ────────────────────────────────────────────────────


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    thread_id: str = Field(default="default", max_length=128)


class ChatResponse(BaseModel):
    response: str
    thread_id: str


class HistoryMessage(BaseModel):
    role: str
    content: str


class ThreadInfo(BaseModel):
    thread_id: str
    checkpoint_count: int


# ── endpoints ──────────────────────────────────────────────────


@router.post("", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    try:
        assistant = _get_assistant()
        # Run the blocking graph in a thread so we don't pin the event loop.
        reply = await asyncio.to_thread(assistant.chat, req.message, req.thread_id)
        return ChatResponse(response=reply, thread_id=req.thread_id)
    except Exception as e:
        logger.exception("Chat failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Chat backend failed: {e}",
        )


@router.get("/history", response_model=list[HistoryMessage])
def history(thread_id: str = Query(default="default")) -> list[HistoryMessage]:
    try:
        assistant = _get_assistant()
        msgs = assistant.get_history(thread_id=thread_id)
        return [HistoryMessage(role=m.get("role", "user"), content=m.get("content", "")) for m in msgs]
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"History fetch failed: {e}")


@router.post("/clear", status_code=status.HTTP_204_NO_CONTENT)
def clear(thread_id: str = Query(default="default")) -> None:
    """Reset a conversation thread by clearing its checkpoint state."""
    try:
        _get_assistant().delete_thread(thread_id)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Clear failed: {e}")


@router.get("/threads", response_model=list[ThreadInfo])
def list_threads() -> list[ThreadInfo]:
    """List all chat threads, newest first."""
    try:
        return [ThreadInfo(**t) for t in _get_assistant().list_threads()]
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"List threads failed: {e}")


@router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_thread(thread_id: str) -> None:
    """Delete all checkpoint rows for a thread."""
    try:
        _get_assistant().delete_thread(thread_id)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Delete thread failed: {e}")


# ── SSE streaming ──────────────────────────────────────────────


async def _stream_response(message: str, thread_id: str) -> AsyncIterator[bytes]:
    """
    Yields Server-Sent Events as the LangGraph agent streams tokens.
    Format: `data: {"delta": "..."}\\n\\n` per chunk, then `data: {"done": true}`.

    PostgresSaver only implements sync checkpointing, so we run the sync
    `stream` iterator in a background thread and relay chunks via a queue.
    """
    import queue
    import threading

    q: queue.Queue = queue.Queue()
    sentinel = object()

    def _run_sync():
        try:
            assistant = _get_assistant()
            reply = assistant.chat(message, thread_id)
            if reply:
                q.put({"delta": reply})
        except Exception as e:
            logger.exception("SSE chat failed")
            q.put({"error": str(e)})
        finally:
            q.put(sentinel)

    threading.Thread(target=_run_sync, daemon=True).start()

    while True:
        # Poll the queue, yielding control back to the event loop between checks
        try:
            item = await asyncio.to_thread(q.get, timeout=0.1)
        except Exception:
            continue
        if item is sentinel:
            break
        yield f"data: {json.dumps(item)}\n\n".encode("utf-8")

    yield b'data: {"done": true}\n\n'


@router.get("/stream")
async def chat_stream(
    q: str = Query(..., min_length=1, max_length=4000),
    thread_id: str = Query(default="default", max_length=128),
):
    return StreamingResponse(
        _stream_response(q, thread_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # disable nginx buffering
            "Connection": "keep-alive",
        },
    )
