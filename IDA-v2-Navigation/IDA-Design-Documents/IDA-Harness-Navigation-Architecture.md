# IDA Harness — Navigation Module Architecture
## Implementation-Ready Reference Design

> **Purpose:** This document is the architecture reference for the Navigation module. It captures the complete, end-to-end design — from the current system's pain points through to the target architecture, request flows, error handling, and performance targets.

---

## Table of Contents

1. [Current System — Pain Points](#1-current-system--pain-points)
2. [Target Architecture — Strangler Fig Migration](#2-target-architecture--strangler-fig-migration)
3. [Navigation Module — Four-Layer Architecture](#3-navigation-module--four-layer-architecture)
4. [Step-by-Step Request Flow (Warm Path)](#4-step-by-step-request-flow-warm-path)
5. [Cold Path — Cache Miss + Embedding Route Selection](#5-cold-path--cache-miss--embedding-route-selection)
6. [Error Flows](#6-error-flows)
7. [Performance Targets](#7-performance-targets)
8. [Key Design Decisions](#8-key-design-decisions)
9. [Implementation Phases](#9-implementation-phases)
10. [Validation Metrics](#10-validation-metrics)
11. [Phase 2 Optimization Options](#11-phase-2-optimization-options)
12. [Open Design Questions](#12-open-design-questions)

---

## 1. Current System — Pain Points

### Current Architecture (As-Is)

The current IDA system consists of:

- **Front End**: Angular application using the **AG-UI protocol** for bidirectional streaming communication
- **User Proxy Agent (UPA)**: Handles pre/post processing including voice-to-text and text-to-voice. Not an AI agent — primarily a routing and processing layer
- **Orchestrator Agent**: The main AI agent that routes all requests to downstream capabilities including Navigation, Q&A, CRUD, Document management, and Reporting

> **Observed latency (from production traces):** Even a simple "go to projects" navigation request pays ~3s (UPA) + ~2s (Orchestrator → Planning) + ~3s (Navigation Agent → UI) = **~8 seconds total**. Complex workflows pay further on top of this. This is the baseline the new design must beat.

```mermaid
flowchart TB
    classDef box  fill:#1e293b,stroke:#475569,color:#e2e8f0,font-weight:bold

    FE["Angular Front End<br/>AG-UI Protocol"]:::box
    UPA["User Proxy Agent (UPA)<br/>Voice↔Text · Pre/Post Processing"]:::box
    ORC["Orchestrator Agent<br/>ALL tools · 12,993 tokens<br/>Navigation · Q&A · CRUD · Document management · Reporting"]:::box
    NAV["Navigation Agent<br/>Route/Entity Resolution → UI"]:::box

    FE  -->|"~3s · UPA processing + model call"| UPA
    UPA -->|"~2s · Orchestrator planning + tool-call generation"| ORC
    ORC -->|"~3s · Navigation agent + route resolution + UI update"| NAV
```

> **Total observed: ~8 seconds for a simple navigation-only request**

### Confirmed Navigation Pain Points

| ID | Pain Point | Observed Impact |
|---|---|---|
| P1 | **12,993-token context** — all agent descriptions loaded regardless of request type | 2.4s LLM routing call for a simple "go to projects" |
| P2 | **Serial entity resolution** — 4 sequential LLM calls (client → engagement → project → work area) | Up to 9.6s additional latency per navigation request |
| P3 | **Key Vault on every request** — credentials fetched per call, not cached | 320ms overhead per navigation request |
| P4 | **No session/user caching** — same entity lookups repeated across requests | Every navigation request hits backend |
| P5 | **No workspace scoping** — agent must disambiguate client/engagement from scratch | Extra LLM call for context disambiguation |
| P6 | **Cold start on Functions** — if deployed on Azure Functions | 2–10s cold start for first navigation of the day |
| P7 | **No structured error schema** — navigation failures return unstructured text | Agent cannot retry automatically; poor user experience |
| P8 | **Context bleed** — cross-engagement navigation in same chat window | Wrong entity resolution when user switches clients |

**Observed end-to-end latency:** 4.8s (best) to 35.6s (worst case) for navigation requests in production.

---

## 2. Target Architecture — Strangler Fig Migration

**Migration Approach:**
A new **Harness Agent Service** is introduced alongside the existing orchestrator. The User Proxy Agent routes requests using a **feature flag** — to the existing orchestrator (for non-migrated features) or the new Harness Agent (for migrated features like Navigation and CRUD).

```mermaid
flowchart TB
    classDef frontend fill:#dbeafe,stroke:#3b82f6,color:#1e3a8a,font-weight:bold
    classDef agent    fill:#ede9fe,stroke:#7c3aed,color:#4c1d95,font-weight:bold
    classDef flag     fill:#fef9c3,stroke:#ca8a04,color:#713f12
    classDef harness  fill:#dcfce7,stroke:#16a34a,color:#14532d,font-weight:bold
    classDef legacy   fill:#fee2e2,stroke:#ef4444,color:#7f1d1d
    classDef mcp      fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
    classDef infra    fill:#fff7ed,stroke:#ea580c,color:#7c2d12
    classDef future   fill:#f0fdf4,stroke:#86efac,color:#166534,font-style:italic
    classDef db       fill:#1e293b,stroke:#475569,color:#e2e8f0

    FE["Frontend"]:::frontend
    UPA["User-Proxy Agent"]:::agent
    FLAG{{"Per-session<br/>feature flag"}}:::flag
    LEGACY["Orchestrator Agent<br/>(legacy path)"]:::legacy
    HARNESS["IDA Harness Service<br/>Deep Agents harness + middleware"]:::harness

    CHECKPTS["checkpoints<br/>(store, future)"]:::infra
    MCPSRV["Domain + capability MCP servers<br/>workplan · info-request · LEM · reminders<br/>Q&A · reporting/NL-query · file I/O · …"]:::mcp
    SDT["SDT / external agents<br/>(A2A subagents)"]:::mcp
    ACA["ACA Dynamic Sessions<br/>(sandbox session pool)"]:::infra
    BLOB["Azure Blob<br/>chat files staging"]:::infra
    SKILLSREG["IDA Skills Registry<br/>(future)"]:::future
    MONGO[("MongoDB<br/>checkpointer · store · registry · data")]:::db

    FE        -->|"AG-UI (SSE)"| UPA
    UPA       --> FLAG
    FLAG      -->|"A2A · flag off (legacy)"| LEGACY
    FLAG      -->|"A2A · flag on"| HARNESS

    CHECKPTS  -. "checkpoints · store · future" .-> MCPSRV
    HARNESS   -->|"MCP"| MCPSRV
    HARNESS   -->|"A2A (subagent primitive)"| SDT
    HARNESS   -->|"execute / upload / download"| ACA
    HARNESS   -->|"files backend"| BLOB
    HARNESS   -->|"skills (future)"| SKILLSREG

    HARNESS   --> MONGO
    MCPSRV    --> MONGO
    SKILLSREG -->|"skills · packages"| MONGO
```

**Migration Sequence:**
1. Navigation Skill + Navigation MCP are built (parallel to existing system)
2. Feature flag routes navigation-intent requests to Harness Agent
3. Validate performance + quality (September 2026 milestone)
4. CRUD module follows the same pattern
5. Orchestrator progressively hollowed out (Strangler Fig)

---

## 3. Navigation Module — Four-Layer Architecture

```mermaid
flowchart TB
    classDef io     fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e,font-weight:bold
    classDef mw     fill:#fef9c3,stroke:#ca8a04,color:#713f12
    classDef skill  fill:#ede9fe,stroke:#7c3aed,color:#4c1d95
    classDef cache  fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef route  fill:#d1fae5,stroke:#059669,color:#064e3b
    classDef err    fill:#fee2e2,stroke:#ef4444,color:#7f1d1d
    classDef resp   fill:#fff7ed,stroke:#ea580c,color:#7c2d12

    L1["LAYER 1 — USER INPUT<br/>Angular Front End · AG-UI Protocol<br/>User types navigation intent"]:::io

    subgraph L2["LAYER 2 — HARNESS AGENT  (AKS · FastAPI · Deep Agent SDK)"]
        direction TB
        MW1["① Tool Selector Middleware<br/>Selects Navigation Skill only · ~94% token reduction"]:::mw
        MW2["② Workspace Context Middleware<br/>Injects active client_id · engagement_id"]:::mw
        MW3["③ HITL Caching Middleware<br/>Caches recent approvals"]:::mw
        SK1["Navigation Skill — Intent Detection<br/>Is this navigation? · confidence score threshold"]:::skill
        SK2["Navigation Skill — Entity Extraction<br/>client · engagement · section · work area"]:::skill
        SK3["Navigation Skill — Entity Resolution<br/>asyncio.gather (4 parallel) · Redis cache first"]:::skill
        SK4["Navigation Skill — Disambiguation<br/>HITL: AG-UI dropdown if ambiguous"]:::skill
        MW1 --> MW2 --> MW3 --> SK1 --> SK2 --> SK3 --> SK4
    end

    subgraph L3["LAYER 3 — NAVIGATION MCP  (AKS · FastAPI Microservice)"]
        direction TB
        C1["Redis Cache Check (3-tier)<br/>Tier 1: Session 30 min · Tier 2: User 4h · Tier 3: Global 1h<br/>HIT → return &lt; 200ms"]:::cache
        C2["Route Selection — Path A: Embedding fast path<br/>text-embedding-3-small · cosine similarity · score ≥ 0.85 → &lt; 1s"]:::route
        C3["Route Selection — Path B: LLM fallback<br/>score &lt; 0.85 → GPT-4o-mini · ≤ 800 tokens → &lt; 3s"]:::route
        C4["Precondition Check<br/>user permission · engagement valid · target exists in period"]:::cache
        C5["Execute Navigation<br/>Build URL + breadcrumb · Write all 3 cache tiers · Return ok: true"]:::cache
        C6["Error Schema<br/>NOT_FOUND · AMBIGUOUS_ENTITY · BACKEND_TIMEOUT · PERMISSION_DENIED<br/>{ ok, error_type, retryable, user_message, error_details }"]:::err
        C1 -->|"MISS"| C2
        C2 -->|"score ≥ 0.85"| C4
        C2 -->|"score &lt; 0.85"| C3
        C3 --> C4
        C4 --> C5
        C1 -->|"error"| C6
        C3 -->|"error"| C6
    end

    L4["LAYER 4 — RESPONSE + FRONT-END UPDATE<br/>Success: AG-UI NavigationCommand → route change · breadcrumb in chat<br/>NOT_FOUND: user_message + route suggestions · AMBIGUOUS: HITL re-prompt<br/>Retryable error: exponential backoff · max 3 retries"]:::resp

    L1      -->|"AG-UI Message"| MW1
    SK4     -->|"Resolved NavigationRequest<br/>client_id · engagement_id · section_id"| C1
    C5      -->|"NavigationResponse · ok: true"| L4
    C6      -->|"ErrorResponse · ok: false"| L4
```

---

## 4. Step-by-Step Request Flow (Warm Path)

### Step 1 — User Sends a Navigation Request

The user types (or speaks): **"Go to the revenue recognition section for Baker Industries"**

The AG-UI protocol sends this to the Harness Agent API (FastAPI on AKS).

---

### Step 2 — Workspace Context Injection

Before the LLM sees the message, the **Workspace Context Middleware** injects the active workspace into the agent's context:

```json
{
  "active_workspace": {
    "client_id": 42,
    "client_name": "Baker Industries",
    "engagement_id": 101,
    "engagement_name": "Revenue Audit 2025",
    "user_id": "usr-789",
    "session_id": "sess-abc-456"
  }
}
```

Why this first? Because "go to revenue recognition" is ambiguous without knowing WHICH engagement. With workspace context injected, the Navigation Skill already knows the engagement — it does not need to ask the user.

---

### Step 3 — Tool Selector Middleware Runs

The **Tool Selector Middleware** analyses the message using semantic similarity:
- "Go to the revenue recognition section" → high similarity to Navigation Skill description
- Q&A Skill: not selected (no question asked)
- CRUD Skill: not selected (no create/update/delete)
- Document Skill: not selected (no document upload or retrieval)

Result: Only the **Navigation Skill** is in the active tool list for this request.
Token budget for this request: **~500 tokens** (Navigation Skill description only) instead of **12,993 tokens** (all skills).

---

### Step 4 — Navigation Skill Runs

The **Navigation Skill** receives the user message + workspace context and performs:

**4a. Intent Confirmation**
Verifies this IS a navigation request (high confidence from tool selector, but the skill also validates):
- Intent: `NAVIGATE`
- Confidence: 0.97

**4b. Entity Extraction**
Extracts named entities from the message:
```
destination = "revenue recognition section"
client = null (not explicitly mentioned → use workspace: Baker Industries)
engagement = null (not explicitly mentioned → use workspace: Revenue Audit 2025)
```

**4c. Entity Resolution (Parallel)**
With `client_id=42` and `engagement_id=101` already known from workspace context, the Navigation Skill only needs to resolve the section name:

```python
# asyncio.gather for parallel resolution (fixes P2 — serial LLM calls)
section_result = await asyncio.gather(
    resolve_section("revenue recognition", engagement_id=101),
    # Other levels already known from workspace context
)
```

Redis cache check: "revenue recognition" in engagement 101 → CACHE HIT (from User Cache, set in previous session)
Result: `section_id = "sec-rev-rec-2025"`, `route = "/ida/clients/42/engagements/101/revenue-recognition"`

**4d. Disambiguation (Not Needed Here)**
Exact match found in cache — no disambiguation required. If multiple matches had been found (e.g., "Revenue Recognition" AND "Revenue Overview"), the skill would surface an AG-UI list to the user.

---

### Step 5 — Navigation Skill Calls Navigation MCP

The Navigation Skill sends a resolved, structured request to the Navigation MCP:

```json
POST /api/v1/navigate
{
  "client_id": 42,
  "engagement_id": 101,
  "section_id": "sec-rev-rec-2025",
  "route": "/ida/clients/42/engagements/101/revenue-recognition",
  "user_id": "usr-789",
  "session_id": "sess-abc-456",
  "trace_id": "trace-xyz-001",
  "span_id": "span-nav-002"
}
```

> `trace_id` and `span_id` are passed through (OpenTelemetry propagation — enables end-to-end tracing).

---

### Step 6 — Navigation MCP Processes the Request

**6a. Redis Cache Check (3-tier)**

Tier 1 — Session Cache (`sess-abc-456 + sec-rev-rec-2025`): MISS (new session)
Tier 2 — User Cache (`usr-789 + 101 + sec-rev-rec-2025`): **HIT**

Cache returns:
```json
{
  "url": "/ida/clients/42/engagements/101/revenue-recognition",
  "breadcrumb": "Baker Industries > Revenue Audit 2025 > Revenue Recognition",
  "cached_at": "2026-07-14T08:12:00Z"
}
```

Since this is a User Cache hit, the MCP skips all route selection and precondition checking.

**6b. Response Construction**

```json
{
  "ok": true,
  "url": "/ida/clients/42/engagements/101/revenue-recognition",
  "breadcrumb": "Baker Industries > Revenue Audit 2025 > Revenue Recognition",
  "navigation_id": "nav-def-789",
  "cache_hit": true,
  "cache_tier": "user",
  "latency_ms": 45
}
```

The session cache is also written so future requests in this session are even faster (Tier 1 hit).

---

### Step 7 — Response Returns to Harness Agent

The Navigation Skill receives the MCP response (`ok: true`).

It formats the agent's response message: **"Navigating to Revenue Recognition in Baker Industries — Revenue Audit 2025"**

The AG-UI NavigationCommand is sent to the Angular front end:
```json
{
  "type": "NAVIGATION",
  "url": "/ida/clients/42/engagements/101/revenue-recognition",
  "display_message": "Navigating to Revenue Recognition in Baker Industries — Revenue Audit 2025",
  "breadcrumb": "Baker Industries > Revenue Audit 2025 > Revenue Recognition"
}
```

---

### Step 8 — Front End Executes Navigation

The Angular front end receives the NavigationCommand via AG-UI protocol.
It executes the route change and updates the breadcrumb trail.
The user is now on the Revenue Recognition page within their current engagement.
The chat shows: **"Navigating to Revenue Recognition in Baker Industries — Revenue Audit 2025"**

**Total time for a User Cache hit: ~45ms** (MCP) + ~100ms (Skill + middleware overhead) = **~150ms total**

---

## 5. Cold Path — Cache Miss + Embedding Route Selection

When no cache hit is found (first time a user navigates to this section):

```mermaid
flowchart TB
    classDef start  fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
    classDef check  fill:#fef9c3,stroke:#ca8a04,color:#713f12
    classDef action fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef result fill:#ede9fe,stroke:#7c3aed,color:#4c1d95

    START(["Navigation MCP receives request"]):::start
    CACHE{{"Redis Check<br/>ALL MISS<br/>session + user + global"}}:::check
    EMBED["Embed query<br/>text-embedding-3-small<br/>~100ms"]:::action
    SIM{{"Cosine similarity vs route catalog<br/>Score ≥ 0.85?"}}:::check
    FAST["Fast path — no LLM<br/>~200ms total additional latency"]:::action
    LLM["LLM Fallback<br/>GPT-4o-mini · ≤ 800 tokens · ~2s"]:::action
    PRE["Precondition Check<br/>user permission · engagement valid · target in period"]:::action
    EXEC["Execute Navigation<br/>Build URL + breadcrumb<br/>Write all 3 cache tiers · Return ok: true"]:::result
    NOTE(["Total time (cold, embedding path): ~400ms"]):::start

    START --> CACHE
    CACHE --> EMBED
    EMBED --> SIM
    SIM   -->|"Yes ≥ 0.85"| FAST
    SIM   -->|"No &lt; 0.85"| LLM
    FAST  --> PRE
    LLM   --> PRE
    PRE   --> EXEC
    EXEC  --> NOTE
```

---

## 6. Error Flows

### Error Flow 1 — Section Not Found

```mermaid
flowchart TB
    classDef user  fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
    classDef mcp   fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef err   fill:#fee2e2,stroke:#ef4444,color:#7f1d1d
    classDef agent fill:#ede9fe,stroke:#7c3aed,color:#4c1d95

    U1(["User: 'Go to the executive summary section'"]):::user
    E1["Navigation MCP — Embedding similarity check<br/>Best match: 'Executive Overview' · score: 0.71<br/>Below 0.85 threshold"]:::mcp
    E2["LLM Fallback — GPT-4o-mini · ≤ 800 tokens<br/>'Cannot find executive summary.<br/>Closest: Executive Overview'"]:::mcp
    E3["Error Response<br/>ok: false · error_type: NOT_FOUND · retryable: false<br/>user_message: 'Did you mean Executive Overview?'<br/>error_details: { similarity_score: 0.71 }"]:::err
    E4["Harness Agent<br/>Surfaces user_message in chat<br/>+ optional 'Executive Overview' suggestion link"]:::agent

    U1 --> E1 --> E2 --> E3 --> E4
```

### Error Flow 2 — Ambiguous Client

```mermaid
flowchart TB
    classDef user  fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
    classDef skill fill:#ede9fe,stroke:#7c3aed,color:#4c1d95
    classDef hitl  fill:#fef9c3,stroke:#ca8a04,color:#713f12
    classDef done  fill:#dcfce7,stroke:#16a34a,color:#14532d

    U2(["User: 'Go to the revenue section for Green'<br/>(no workspace selected)"]):::user
    S1["Navigation Skill — Entity Extraction<br/>client = 'Green' (ambiguous)"]:::skill
    S2["Entity Resolution: asyncio.gather<br/>Redis: no match · DB: 3 clients match 'Green' prefix<br/>Green LLC (55) · Green Partners (73) · Greenfield Corp (91)"]:::skill
    H1["HITL Activation<br/>AG-UI dropdown: 'Which client did you mean?'<br/>[ Green LLC | Green Partners | Greenfield Corp ]"]:::hitl
    S3["User selects: Green LLC<br/>Navigation Skill re-runs with client_id = 55<br/>Proceeds to Navigation MCP"]:::done

    U2 --> S1 --> S2 --> H1 --> S3
```

### Error Flow 3 — Backend Timeout (Retryable)

```mermaid
flowchart TB
    classDef mcp   fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef err   fill:#fee2e2,stroke:#ef4444,color:#7f1d1d
    classDef retry fill:#fef9c3,stroke:#ca8a04,color:#713f12
    classDef done  fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e

    T1["Navigation MCP<br/>Route lookup service times out (&gt; 3000ms)"]:::mcp
    T2["Error Response<br/>ok: false · error_type: BACKEND_TIMEOUT · retryable: true<br/>user_message: 'Navigation took longer than expected...'<br/>error_details: { timeout_ms: 3000, service: route-lookup-service }"]:::err
    T3["Harness Retry Middleware<br/>retryable: true → retry after 1s (exponential backoff)"]:::retry
    T4["Attempt 2: route lookup responds (transient timeout resolved)<br/>Navigation succeeds<br/>User sees: 'Navigating to Revenue Recognition...'"]:::done

    T1 --> T2 --> T3 --> T4
```

---

## 7. Performance Targets

| Scenario | Target Latency | How Achieved |
|---|---|---|
| Session Cache Hit (repeat nav in same session) | **< 50ms** | Redis Tier 1 (session-scoped) |
| User Cache Hit (nav to same section, different session) | **< 200ms** | Redis Tier 2 (user-scoped, 4hr TTL) |
| Global Cache Hit (any user, same engagement) | **< 200ms** | Redis Tier 3 (engagement-scoped, 1hr TTL) |
| Cold path — embedding fast path | **< 1 second** | text-embedding-3-small + cosine similarity |
| Cold path — LLM fallback | **< 3 seconds** | GPT-4o-mini, ≤ 800 tokens |
| End-to-end (cache hit) | **< 300ms** | Harness middleware + MCP (Tier 2 hit) |
| End-to-end (cold LLM) | **< 4 seconds** | Harness + entity resolution + MCP |
| Entity resolution (4-level parallel) | **< 40ms** | asyncio.gather, Redis cache first |

**Current baseline (to beat):** 4.8s–35.6s observed end-to-end latency in production.

---

## 8. Key Design Decisions

| Decision | What Was Decided | Why |
|---|---|---|
| **Pattern** | Skills + Light MCP | NL in Skill, execution in MCP; independently deployable and testable |
| **Framework** | Deep Agent SDK + FastAPI on AKS | Warm pods (no cold start); HPA scaling; co-location with Redis |
| **Entity resolution** | asyncio.gather (parallel, 4 levels) | Serial LLM calls = 9.6s; parallel = ~40ms. Non-negotiable for performance |
| **Caching** | Redis 3-tier (session / user / global) | Cache hit = < 200ms; covers ~80%+ of repeat navigation |
| **Route matching** | Embedding-first (0.85 threshold), LLM fallback | LLM called only when embedding insufficient; 95%+ of requests avoid LLM entirely |
| **LLM size (fallback)** | GPT-4o-mini (≤ 800 tokens) | Right-sized; no need for a larger model for route matching |
| **Error schema** | `{ ok, error_type, retryable, user_message, error_details }` | Standard across all MCPs; enables centralised retry + error surfacing middleware |
| **Infrastructure** | AKS (not Azure Functions) | Navigation is latency-critical; cold starts unacceptable for navigation UX |
| **Workspace context** | Explicit workspace selection at session start | Eliminates context bleed; entity resolution uses known scope |
| **Disambiguation** | AG-UI dropdown/list via HITL middleware | Structured input faster and more reliable than free-text clarification |
| **Observability** | OpenTelemetry trace+span ID end-to-end | Full tracing from UI through Skill through MCP — full visibility |
| **Deployment** | Minimum 2 replicas (HA) + HPA | Navigation is always-on feature; no single pod failure can cause outage |

---

## 9. Implementation Phases

The Navigation module implementation is planned in four phases, with the first milestone being an evidence pack:

```mermaid
flowchart TB
    classDef phase  fill:#ede9fe,stroke:#7c3aed,color:#4c1d95,font-weight:bold
    classDef output fill:#dcfce7,stroke:#16a34a,color:#14532d

    P0["Phase 0 — Baseline<br/>Production traces · p50/p95 stage latency<br/>Token split breakdown · prior failure examples"]:::phase
    O0(["Evidence pack: quantified problem"]):::output
    P1["Phase 1 — Design<br/>Navigation intent taxonomy<br/>Early Navigation Classifier contract<br/>Fallback matrix (bypass vs. full orchestrator)"]:::phase
    O1(["Classifier specification + design review"]):::output
    P2["Phase 2 — Build<br/>Feature-flagged Early Navigation Classifier<br/>Cache-first path (Redis) · embedding-based route match"]:::phase
    O2(["Working fast path (feature-flagged off by default)"]):::output
    P3["Phase 3 — Validate<br/>Baseline vs. optimized comparison report<br/>Load test results · runtime dashboard"]:::phase
    O3(["Controlled rollout to production — September 2026 milestone"]):::output

    P0 --> O0 --> P1 --> O1 --> P2 --> O2 --> P3 --> O3
```

**Current status:** Phase 0 complete (evidence pack from production trace analysis). Phase 1 in progress. Phases 2–3 are the next delivery milestones.

---

## 10. Validation Metrics

These are the metrics required to prove the Navigation module's fast path is working in production:

| Metric | Why It Matters |
|---|---|
| **p50/p95 latency by stage** | Shows exactly where time is removed (UPA → Classifier → Cache → MCP) |
| **Planner bypass rate** | Measures fast-path adoption — what % of navigation avoids full Orchestrator |
| **Fallback rate and reason** | Validates safety behaviour — classifier is falling back appropriately |
| **Misroute/error rate** | Quality gate — navigation errors should not increase during rollout |
| **Cache hit rate** | Measures reuse effectiveness — target: ≥ 80% cache hit for repeat navigation |
| **Token count by component** | Proves cost reduction — target: 73.8% reduction (12,993 → 3,400 tokens) |

**Evidence traces required before production sign-off:**
1. Deterministic navigation trace (high-confidence, cache hit, fast path)
2. Ambiguous navigation trace (disambiguation, HITL, fallback to orchestrator)
3. Multi-agent workflow trace (navigation embedded in a complex Q&A+CRUD workflow)

---

## 11. Phase 2 Optimization Options

After the core fast path (Phase 2 Build) is validated, these additional optimizations are available. They are ordered roughly by expected value vs. implementation complexity:

### Batch A — Data Layer Optimizations (highest leverage)

| Optimization Option | What It Adds | Expected Value | Risk / Dependency |
|---|---|---|---|
| **Route catalog / sitemap** | Pages, aliases, URL templates, params, permissions | Deterministic route lookup (no LLM needed) | Metadata ownership and versioning |
| **Frontend direct-route payload** | Stable route ID or alias from menu / UI action | Avoids LLM intent detection entirely for menu clicks | Frontend/backend contract needed |
| **Session navigation cache** | Intent-hash + target reuse within same session | Faster repeat navigation in same session | Permission and stale-data invalidation |
| **User entity cache** | Authorized client/project/work-area list | Avoids repeated entity DB lookup | TTL and authorization change handling |
| **Precomputed route embeddings** | Pre-computed embeddings for route descriptions and aliases | Faster semantic route matching (no live embedding call) | Refresh when routes change |
| **Entity embedding index** | Embeddings for entity names, aliases, metadata | Better natural-language entity navigation | Ambiguity threshold and index refresh |
| **Compact LLM fallback** | LLM only receives top route/entity shortlist | Lower token cost than full planner for LLM fallback | Strict output schema and validation |
| **Planner prompt budgeting** | Token budgets and section-level telemetry | Reduces cost outside fast path | Requires reliable token logging |
| **Agent-card dynamic loading** | Load only relevant agent descriptions per request | Scales better as agents grow (avoids 12,993-token problem at scale) | Needs reliable coarse classifier |

### Batch B — Runtime Optimizations

| Optimization Option | What It Adds | Expected Value | Risk / Dependency |
|---|---|---|---|
| **Response-review guard** | Skip review LLM for deterministic JSON navigation responses | Avoids unnecessary LLM latency post-navigation | Preserve voice/accessibility cases |
| **Key Vault hot-path cache** | Load secrets at startup or with short TTL | Removes repeated Key Vault lookup overhead (fixes P3) | Secret rotation / security policy |
| **Parallel plan execution** | Run dependency-free workflow branches concurrently | Faster complex workflows (fixes P2 for multi-level resolution) | Explicit dependency validation |
| **Model-role mapping** | Smaller model for classifier/normalizer; stronger model for planner | Cost and latency reduction across model calls | Quality benchmark required |
| **Prompt compression trial** | Compress large planner prompts before sending | Token reduction without full architecture redesign | Regression and quality testing |
| **Runtime dashboard** | Live: p50/p95, fallback rate, cache hits, tokens, misroutes | Enables measured rollout and rollback control | Consistent telemetry field names |

---

## 12. Open Design Questions

| Question | Impact |
|---|---|
| How does entity resolution handle new/renamed entities? | If a client is renamed, old cached routes go stale — cache invalidation strategy needed |
| What is the 4-level hierarchy data model? (client → engagement → project → work area IDs) | MCP needs the exact schema to query; Skill needs it to resolve entities |
| How does cross-engagement navigation work? (User switches client mid-session) | Workspace context must be re-scoped; old chat context managed |
| What route database does the Navigation MCP query? (structure, size, index type) | Determines embedding search latency and accuracy at scale |
| How are alias routes handled? ("projects" → same as "Work Areas") | Common aliases must short-circuit before embedding — alias table needed |
| What is the TTL strategy for each Redis cache tier? | Stale cache = wrong navigation; too short = no cache benefit |

---

## Related Documents

| Document | Purpose |
|---|---|
| [IDA-Harness-Navigation-Overview.md](IDA-Harness-Navigation-Overview.md) | Quick-reference overview of the Navigation module |
| [IDA-v2-Architecture-and-Navigation-latest-updates.md](IDA-v2-Architecture-and-Navigation-latest-updates.md) | Latest state — design decisions, measured data, FAQ |

---
