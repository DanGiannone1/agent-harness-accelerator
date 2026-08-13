"""FastAPI entry point — IDA Navigation Agent.

Wraps the deepagents-based navigation agent (src/agents/agent_runtime.py) in
an HTTP service. This is what gives azure-monitor-opentelemetry's
auto-instrumentation an HTTP layer to attach to for EVENT/RES/DURATION
tracing in Application Insights. See README.md for the full architecture.

Run:
    python main.py     # http://localhost:8000
"""
from __future__ import annotations

import sys
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

load_dotenv()

# setup_tracing() must run before FastAPI/httpx auto-instrumentation can attach,
# so it happens at import time, before `app = FastAPI()` is constructed.
from src.services.tracing import flush_tracing, setup_tracing  # noqa: E402

_tracing_enabled, _ikey_hint = setup_tracing()

from src.agents.agent_runtime import build_agent  # noqa: E402
from sessions import SessionStore  # noqa: E402
from sse_stream import stream_turn  # noqa: E402

_state: dict = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if _tracing_enabled:
        print(f"[ida-navigation] App Insights configured (ikey={_ikey_hint})")
    else:
        print("[ida-navigation] App Insights NOT configured — set APPLICATIONINSIGHTS_CONNECTION_STRING in .env")

    _state["agent_handle"] = build_agent()
    _state["sessions"] = SessionStore()
    print(f"[ida-navigation] Agent ready — model={_state['agent_handle'].model_cfg.deployment}")
    print("[ida-navigation] NOTE: InMemorySaver is process-lifetime only — restarting this "
          "process silently loses every conversation (see README.md, Known limitations).")

    yield

    if _tracing_enabled:
        flush_tracing()


app = FastAPI(title="IDA Navigation Agent", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    # Both hostnames for localhost dev — "localhost" and "127.0.0.1" are different
    # CORS origins even though they're the same machine, and a browser that opened
    # one while this only allowed the other fails fetch() with a bare
    # "TypeError: Failed to fetch", not an obvious CORS error message.
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class MessageRequest(BaseModel):
    prompt: str


@app.get("/health")
async def health():
    return {"status": "ok", "service": "ida-navigation-backend"}


@app.post("/sessions")
async def create_session():
    session = _state["sessions"].create()
    return {"session_id": session.session_id, "thread_id": session.thread_id}


@app.get("/sessions/{session_id}")
async def get_session(session_id: str):
    session = _state["sessions"].get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"session_id": session.session_id, "turn_count": session.turn_count}


@app.delete("/sessions/{session_id}")
async def delete_session(session_id: str):
    if not _state["sessions"].delete(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"status": "deleted"}


@app.post("/sessions/{session_id}/messages")
async def post_message(session_id: str, body: MessageRequest):
    session = _state["sessions"].get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    _state["sessions"].increment_turn(session_id)

    return StreamingResponse(
        stream_turn(_state["agent_handle"], session.thread_id, body.prompt),
        media_type="text/event-stream",
    )


if __name__ == "__main__":
    import uvicorn

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)
