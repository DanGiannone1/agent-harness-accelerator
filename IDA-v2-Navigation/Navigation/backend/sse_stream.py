"""Maps deepagents' astream_events() -> AG-UI-shaped SSE events, and creates the
manual OTel spans around it.

Span hierarchy (see README.md §4 for the full execution-flow diagram):
    navigation.turn (opens on request, closes on RUN_FINISHED/RUN_ERROR)
      chat {deployment}   (brackets on_chat_model_start/end, one per LLM call)
      {tool} execute_tool (brackets on_tool_start/end, one per product tool call)

Deliberate simplifications vs. a full production AG-UI event contract:
  - tool result `status` is simplified to "resolved" | "error" (no
    commit/conflict semantics — the navigation tools are read-only mocks)
  - no NAVIGATION_RESOLVED — no real router to navigate yet
  - TURN_STATS is an addition beyond the standard contract, surfacing
    per-turn cost/latency for developer visibility
"""
from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncGenerator

from opentelemetry.trace import StatusCode

from src.agents.agent_runtime import AgentHandle
from src.services.tracing import get_tracer, safe_attr

_tracer = get_tracer()

# read_file is deepagents' native skill-loader tool (see agent_runtime.py's
# skills= wiring). It's how the model pulls in SKILL.md — not one of the 6
# navigation tools, so it doesn't appear in the UI's tool-trace panel. It
# still gets its own OTel span for anyone tracing the run.
INTERNAL_TOOLS = frozenset({"read_file"})


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


def _chunk_text(chunk) -> str:
    content = getattr(chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts)
    return ""


def _extract_tokens(message) -> dict[str, int]:
    if um := getattr(message, "usage_metadata", None):
        return {
            "prompt":     um.get("input_tokens", 0),
            "completion": um.get("output_tokens", 0),
            "total":      um.get("total_tokens", 0),
        }
    meta  = getattr(message, "response_metadata", {}) or {}
    usage = meta.get("token_usage") or meta.get("usage") or {}
    return {
        "prompt":     usage.get("prompt_tokens", usage.get("input_tokens", 0)),
        "completion": usage.get("completion_tokens", usage.get("output_tokens", 0)),
        "total":      usage.get("total_tokens", 0),
    }


def _safe_error_message(error: Exception) -> str:
    """Map provider failures to fixed, browser-safe messages — never the raw
    exception text, which could leak endpoint/deployment details."""
    message = str(error).lower()
    if "429" in message or "rate limit" in message or "too many requests" in message:
        return "The AI service is temporarily rate-limited. Please wait and try again."
    if any(marker in message for marker in ("content_filter", "responsible ai", "filtered")):
        return "I can't act on that request — it was flagged by the safety filter."
    return "The assistant could not complete that request. Please retry."


async def stream_turn(handle: AgentHandle, thread_id: str, prompt: str) -> AsyncGenerator[str, None]:
    run_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}
    inp = {"messages": [{"role": "user", "content": prompt}]}

    t_start = time.perf_counter()

    with _tracer.start_as_current_span("navigation.turn") as turn_span:
        turn_span.set_attribute("session.thread_id", thread_id)
        turn_span.set_attribute("run_id", run_id)
        safe_attr(turn_span, "input.user_message", prompt)

        yield _sse({"type": "RUN_STARTED", "run_id": run_id, "thread_id": thread_id})

        message_started = False
        current_msg_id = ""
        open_tool_spans: dict[str, object] = {}
        open_tool_calls: dict[str, dict] = {}
        chat_span_cm = None
        chat_span = None
        tools_called = 0
        llm_calls = 0
        totals = {"prompt": 0, "completion": 0, "total": 0}
        last_deployment = handle.model_cfg.deployment

        try:
            async for ev in handle.agent.astream_events(inp, config=config, version="v2"):
                kind = ev.get("event")
                name = ev.get("name")

                if kind == "on_chat_model_start":
                    llm_calls += 1
                    chat_span_cm = _tracer.start_as_current_span(f"chat {last_deployment}")
                    chat_span = chat_span_cm.__enter__()
                    chat_span.set_attribute("session.thread_id", thread_id)
                    chat_span.set_attribute("gen_ai.system", "az.ai.openai")
                    chat_span.set_attribute("gen_ai.request.model", last_deployment)
                    chat_span.set_attribute("az.namespace", "Microsoft.CognitiveServices")
                    chat_span.set_attribute("gen_ai.operation.name", "chat")

                elif kind == "on_chat_model_stream":
                    text = _chunk_text(ev["data"].get("chunk"))
                    if not text:
                        continue
                    if not message_started:
                        current_msg_id = str(uuid.uuid4())
                        message_started = True
                        yield _sse({"type": "TEXT_MESSAGE_START", "message_id": current_msg_id, "role": "assistant"})
                    yield _sse({"type": "TEXT_MESSAGE_CONTENT", "message_id": current_msg_id, "delta": text})

                elif kind == "on_chat_model_end":
                    if message_started:
                        yield _sse({"type": "TEXT_MESSAGE_END", "message_id": current_msg_id})
                        message_started = False
                    output = (ev.get("data") or {}).get("output")
                    tokens = _extract_tokens(output) if output is not None else {}
                    totals["prompt"] += tokens.get("prompt", 0)
                    totals["completion"] += tokens.get("completion", 0)
                    totals["total"] += tokens.get("total", 0)
                    if chat_span is not None:
                        chat_span.set_attribute("gen_ai.usage.input_tokens", tokens.get("prompt", 0))
                        chat_span.set_attribute("gen_ai.usage.output_tokens", tokens.get("completion", 0))
                        chat_span.set_status(StatusCode.OK)
                        chat_span_cm.__exit__(None, None, None)
                        chat_span = None
                        chat_span_cm = None

                elif kind == "on_tool_start":
                    call_id = ev.get("run_id") or str(uuid.uuid4())
                    args = (ev.get("data") or {}).get("input")
                    args_str = json.dumps(args, default=str) if args else None
                    open_tool_calls[call_id] = {"name": name, "args": args}

                    if name in INTERNAL_TOOLS:
                        span_cm = _tracer.start_as_current_span("skill_load execute_tool")
                    else:
                        span_cm = _tracer.start_as_current_span(f"{name} execute_tool")
                    span = span_cm.__enter__()
                    span.set_attribute("session.thread_id", thread_id)
                    span.set_attribute("tool.name", name)
                    if args_str:
                        safe_attr(span, "input.value", args_str)
                    open_tool_spans[call_id] = (span_cm, span)

                    if name not in INTERNAL_TOOLS:
                        yield _sse({"type": "TOOL_CALL_START", "tool_call_id": call_id, "tool_call_name": name})
                        if args_str:
                            yield _sse({"type": "TOOL_CALL_ARGS", "tool_call_id": call_id, "delta": args_str})

                elif kind == "on_tool_end":
                    call_id = ev.get("run_id")
                    entry = open_tool_calls.pop(call_id, None)
                    span_entry = open_tool_spans.pop(call_id, None)
                    if entry is None or span_entry is None:
                        continue
                    name = entry["name"]
                    result = (ev.get("data") or {}).get("output")
                    result_text = getattr(result, "content", result)
                    result_str = str(result_text)
                    is_error = result_str.startswith("ERROR:")

                    span_cm, span = span_entry
                    safe_attr(span, "output.value", result_str)
                    span.set_status(StatusCode.ERROR if is_error else StatusCode.OK)
                    span_cm.__exit__(None, None, None)

                    if name not in INTERNAL_TOOLS:
                        tools_called += 1
                        payload = {
                            "type": "TOOL_CALL_RESULT",
                            "tool_call_id": call_id,
                            "result": {"status": "error" if is_error else "resolved", "result": result_str},
                        }
                        yield _sse(payload)
                        yield _sse({"type": "TOOL_CALL_END", "tool_call_id": call_id})

            if message_started:
                yield _sse({"type": "TEXT_MESSAGE_END", "message_id": current_msg_id})

            latency_ms = (time.perf_counter() - t_start) * 1000
            turn_span.set_attribute("total_tokens", totals["total"])
            turn_span.set_attribute("llm.calls", llm_calls)
            turn_span.set_attribute("tools.called", tools_called)
            turn_span.set_attribute("latency_ms", round(latency_ms))
            turn_span.set_status(StatusCode.OK)

            yield _sse({
                "type": "TURN_STATS",
                "prompt_tokens": totals["prompt"],
                "completion_tokens": totals["completion"],
                "total_tokens": totals["total"],
                "latency_ms": round(latency_ms),
                "model": last_deployment,
                "llm_calls": llm_calls,
            })
            yield _sse({"type": "RUN_FINISHED", "run_id": run_id, "thread_id": thread_id})

        except Exception as exc:
            turn_span.record_exception(exc)
            turn_span.set_status(StatusCode.ERROR, str(exc))
            yield _sse({"type": "RUN_ERROR", "message": _safe_error_message(exc)})
