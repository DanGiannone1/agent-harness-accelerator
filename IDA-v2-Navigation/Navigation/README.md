# IDA v2 Navigation — FastAPI + Deep Agents Runtime + Next.js UI

A navigation assistant built on the real `deepagents` agent runtime, served over FastAPI with
streaming (SSE), and exercised through a Next.js chat UI. This is a first version: navigation only —
no authentication, no persistent storage, no CRUD — built to demonstrate the runtime, transport, and
observability pattern cleanly before those pieces are added.

---

## Table of contents

1. [Overview](#1-overview)
2. [How to run it](#2-how-to-run-it)
3. [Architecture at a glance](#3-architecture-at-a-glance)
4. [Complete execution flow](#4-complete-execution-flow)
5. [Code walkthrough](#5-code-walkthrough)
6. [DeepAgents features used, and why](#6-deepagents-features-used-and-why)
7. [Best practices followed](#7-best-practices-followed)
8. [What this sample includes vs. what production typically adds](#8-what-this-sample-includes-vs-what-production-typically-adds)
9. [Evaluation](#9-evaluation)
10. [Known limitations](#10-known-limitations)

---

## 1. Overview

The assistant handles three things through one merged skill: navigating to a page, checking access to
a page, and listing what it can do. It runs on Azure OpenAI (`gpt-4o`), remembers conversation context
within a session, streams its replies token-by-token, and every turn is traced end-to-end in
Application Insights — from the inbound HTTP request down to each individual tool call.

**What's deliberately not here yet:** authentication, a persistent database, file upload, a real
destination catalog with real pages behind it, and any tools beyond navigation (no create/update/
delete of anything). Those are natural next additions, not oversights — see §10.

---

## 2. How to run it

Two terminals.

**Backend** (FastAPI on `:8000`):
```powershell
cd Navigation\backend
.venv\Scripts\python.exe main.py
```
Uses Azure CLI login (`az login`) for authentication — set `AZURE_ENDPOINT` / `AZURE_DEPLOYMENT` in
`.env` and you're running.

**Frontend** (Next.js on `:3000`):
```powershell
cd Navigation\frontend
npm run dev
```

Open **http://localhost:3000** and try:
```
go to workplan for Acme Corp
now check if I have access to it        ← follow-up; tests conversation memory
can I access the risk assessment page?
what can you do?
```

**Eval harness** (backend must be running — see §9):
```powershell
cd Testing\1.Code-Check-Eval
..\..\Navigation\backend\.venv\Scripts\python.exe run_eval.py --target http://localhost:8000
```

If a port is stuck from a previous run:
```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | Select OwningProcess
Stop-Process -Id <PID> -Force
```

---

## 3. Architecture at a glance

```
Browser (localhost:3000)
   │  same-origin fetch to /api/*
   ▼
Next.js dev server ── rewrites /api/* ──► FastAPI backend (localhost:8000)
                                              │
                                              ├─ sessions.py           session_id → thread_id (identity only)
                                              ├─ agent_runtime.py      builds the deepagents graph once at startup
                                              ├─ sse_stream.py         streams the graph's events out as SSE
                                              └─ tracing.py            configures Application Insights export
                                              │
                                              ▼
                                        Azure OpenAI (gpt-4o) ──► Application Insights
```

The browser never talks to the backend directly — Next.js proxies `/api/*` server-side. This keeps the
whole app same-origin from the browser's perspective, which avoids an entire class of cross-origin
fetch problems in corporate/locked-down environments.

The one idea worth understanding before reading the code: **the session record and the conversation
itself are two different things.** `sessions.py` only ever holds a `session_id → thread_id` mapping —
identity, nothing else. The agent's checkpointer (inside the `deepagents` graph) is what actually
remembers what was said, keyed by `thread_id`. This is what makes a follow-up like "now check if I
have access to it" work correctly.

---

## 4. Complete execution flow

```mermaid
flowchart TD
    RUN(["start: python main.py"])

    subgraph BOOT["Startup — runs once"]
        direction TB
        IMP["1. Imports<br/>main.py loads config, model_builder, tracing, agent_runtime"]
        ENV["2. setup_tracing()<br/>configure_azure_monitor() — runs BEFORE the FastAPI app object<br/>exists, so HTTP auto-instrumentation can attach to it"]
        APP["3. FastAPI app created<br/>CORS restricted to localhost:3000, lifespan handler registered"]
        CFG["4. Lifespan startup: build_agent()<br/>AgentConfig reads appsettings.json for the model deployment name<br/>AzureChatOpenAI built via DefaultAzureCredential"]
        SKILL["5. Skill loaded<br/>SKILL.md read once, appended to the system prompt<br/>also passed to skills= for native progressive-disclosure loading"]
        GRAPH["6. create_deep_agent<br/>model, 6 tools, system_prompt, ToolExclusionMiddleware,<br/>InMemorySaver checkpointer, skills, compiled once"]
        SESS["7. SessionStore created, empty in-memory dict"]
        IMP --> ENV --> APP --> CFG --> SKILL --> GRAPH --> SESS
    end

    RUN --> BOOT

    subgraph TURN["Per HTTP request, repeats for every user message"]
        direction TB
        REQ(["POST /sessions/id/messages with prompt"])
        LOOKUP["1. Look up session, get thread_id"]
        STREAM["2. agent.astream_events with thread_id, version v2"]

        subgraph EVENTS["3. Per event from the graph"]
            direction TB
            CHAT["on_chat_model_start/stream/end<br/>opens and closes a chat OTel span<br/>emits TEXT_MESSAGE_START/CONTENT/END over SSE"]
            TOOL["on_tool_start/end<br/>opens and closes an execute_tool OTel span<br/>emits TOOL_CALL_START/ARGS/RESULT/END over SSE<br/>skill-loading calls get a span but no SSE event"]
        end

        STATS["4. Turn complete<br/>emit TURN_STATS: tokens, latency, model, LLM call count<br/>emit RUN_FINISHED, close the turn-level OTel span"]

        REQ --> LOOKUP --> STREAM --> EVENTS --> STATS
    end

    BOOT --> TURN

    subgraph UI["Browser, concurrently"]
        direction TB
        RECV["useAgentSession reads the SSE stream"]
        RENDER["Updates message text, tool-trace panel,<br/>navigation panel, and turn-stats line as events arrive"]
        RECV --> RENDER
    end

    STATS -.->|SSE frames, streamed live| RECV
```

---

## 5. Code walkthrough

### Backend (`backend/`)

| Module | Role |
|---|---|
| `main.py` | FastAPI app: five routes (`/health`, session CRUD, `POST /sessions/{id}/messages`), CORS, lifespan-managed startup |
| `sessions.py` | `session_id → thread_id` identity mapping — deliberately holds nothing else |
| `src/agents/agent_runtime.py` | Builds the one process-lifetime `deepagents` graph: model, tools, system prompt, tool exclusion, checkpointer, skill loading |
| `sse_stream.py` | Converts the graph's event stream into SSE frames for the browser, and into OTel spans for Application Insights, at the same time |
| `src/services/config.py` | Reads `appsettings.json` for the model deployment configuration |
| `src/services/model_builder.py` | Builds the `AzureChatOpenAI` client via `DefaultAzureCredential` |
| `src/services/tracing.py` | Configures the Azure Monitor exporter; a helper that safely truncates oversized span attributes |
| `src/skills/shared/tools.py` | The 6 navigation tools: `navigate`, `lookup_client_engagement`, `lookup_work_area`, `lookup_entity`, `check_access`, `list_capabilities` |
| `skills/ida_agent/SKILL.md` | The one skill — navigation, access checks, help, as a step-by-step process the model follows |

### Frontend (`frontend/`)

| File | Role |
|---|---|
| `next.config.ts` | Proxies `/api/*` to the backend — see §3 |
| `src/hooks/useAgentSession.ts` | Owns the session lifecycle and the per-turn state machine — parses each SSE event and updates React state |
| `src/lib/sse.ts` / `src/lib/types.ts` | SSE frame parsing and the typed event shapes |
| `src/components/*` | `AssistantPanel`, `MessageList`, `MessageBubble`, `ToolTrace`, `TurnStats`, `InputBar`, `NavigationPanel` |
| `src/app/page.tsx` | Two-panel layout: navigation panel (left) + chat (right) |

---

## 6. DeepAgents features used, and why

| Feature | Used? | Why |
|---|---|---|
| `create_deep_agent(model, tools, system_prompt, ...)` | Yes | The core agent construction call |
| `checkpointer` (`InMemorySaver`) + `thread_id` | Yes | Real conversation memory — a follow-up question can reference what was just said |
| `.astream_events(version="v2")` | Yes | Token-level text streaming and structured tool-call events, not a single blocking response |
| `middleware=[ToolExclusionMiddleware(...)]` | Yes | Keeps the model's visible tool set to exactly the 6 navigation tools — the framework's own built-in planning/filesystem tools are hidden |
| `skills=[...]` | Yes | Native progressive-disclosure skill loading |
| `subagents=`, `memory=`, `permissions=`, `response_format=`, `store=` | Not yet | Each has a specific reason it isn't needed for a single-capability, single-skill, single-session v1 — genuine next steps as the surface grows, not omissions |

---

## 7. Best practices followed

- **Exact dependency pinning**, not version ranges — a newer combination of the same libraries was
  tested and found to break; the working combination is pinned exactly in `requirements.txt`.
- **A deliberate tool allow-list**, not "whatever the framework attaches by default" — the agent's
  built-in planning/filesystem tools are explicitly hidden so the model's capability surface matches
  the product contract.
- **Session identity and conversation state are kept separate** — see §3 — so clearing a session can
  never accidentally corrupt or leak conversation history.
- **Same-origin frontend traffic** via a server-side proxy, not direct cross-origin calls from the
  browser — removes a whole class of CORS/browser-security failure modes.
- **CORS scoped explicitly** to the known frontend origin, not wildcarded.
- **Errors never leak raw exception text** to the client — provider failures (rate limits, content
  filtering) are mapped to fixed, safe messages before they reach the SSE stream.
- **One failed tool call doesn't fail the whole turn** — errors are reported as a structured result,
  not an unhandled exception that kills the stream.
- **Every span correlated by session/thread ID**, so a whole conversation — not just one turn — can be
  reconstructed from Application Insights.
- **Automated eval from day one**, not added after the fact — see §9.

---

## 8. What this sample includes vs. what production typically adds

| Area | This sample | Typically added for production |
|---|---|---|
| Authentication | None | Identity provider integration |
| Session persistence | In-memory, lost on restart | A real datastore |
| Tool set | 6 navigation tools | Broader capability set, scoped per request type |
| Tool loading | All tools available every turn | Loading only the tools relevant to the current request |
| Error contract | Ad hoc strings | A structured schema (status / error type / retryable / user-facing message) |
| Multi-user scoping | None — single implicit user | Explicit workspace/session scoping per user |
| Destination catalog | Mock routes, display-only | Real pages backed by real data |
| Evaluation | Automated code-check harness (§9) | Layered with judge-graded and reliability metrics |

None of the right-hand column is a criticism of the left — this is an intentionally scoped first
version, and each row is a concrete, well-understood next step rather than an open question.

---

## 9. Evaluation

See **[`../Testing/`](../Testing/README.md)** for the full picture: what's tested, how the harness
works, why automated eval matters for something non-deterministic, and the phase-by-phase build-out of
the additional evaluation approaches (including Azure AI Foundry's built-in agent evaluators). It lives
one level up, as a sibling of this `Navigation/` folder, not nested inside it — the eval harness only
talks to the backend over HTTP, so it has no code dependency on this folder. It's organized as a
learning curve — [`../Testing/1.Code-Check-Eval/`](../Testing/1.Code-Check-Eval/) is built today, each
subsequent numbered phase adds one new testing dimension, and
[`../Testing/6.Complete-Solution/`](../Testing/6.Complete-Solution/) is the combined deliverable.

---

## 10. Known limitations

- **Conversation memory is process-lifetime only.** Restarting the backend loses every conversation —
  there is no persistence layer. A visible log line marks this at startup.
- **The navigation panel is a label, not a real screen.** It displays the route the `navigate` tool
  resolved to; there's no real page behind it yet. Straightforward to add — the route catalog it
  reflects already exists.
- **The tool-trace panel shows raw tool calls**, not a summarized "action taken" line. Fine for
  development visibility; worth revisiting for an end-user-facing surface.
- **Skill loading is somewhat duplicated.** The skill is both passed to `skills=` (native loading) and
  eagerly included in the system prompt, because relying on native loading alone was found to be
  unreliable for a single-skill setup — verified empirically, not assumed. This costs some token
  overhead and is worth revisiting once there's more than one skill to actually load progressively.
