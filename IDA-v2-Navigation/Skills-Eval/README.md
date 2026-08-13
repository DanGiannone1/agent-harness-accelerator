# Waza Skill Evaluation — IDA Navigation Agent

This guide explains how the Waza evaluation suite for the IDA Navigation Agent is structured, what
happens when an evaluation runs, and how to interpret the results.

---

## 1. Waza Overview

[Waza](https://github.com/microsoft/waza) is an open-source CLI for evaluating a single agent skill
file in isolation. It loads a `SKILL.md`, provides it to a host agent, supplies a set of mocked
tools in place of the real backend, sends a prompt, records the resulting transcript, and applies
pass/fail rules to what the agent did.

The suite answers one focused question: **does the guidance in `SKILL.md` route a given prompt to
the correct tool?**

Waza does not exercise the production FastAPI backend, the LangGraph runtime, or any database.
Outcome-level correctness is covered separately by the end-to-end suite in
`../Testing/1.Code-Check-Eval/`.

### 1.1 References

- Waza overview — https://microsoft.github.io/waza/
- Setup guide — https://microsoft.github.io/waza/getting-started/
- CSA Workbench — https://github.com/DanGiannone1/csa-workbench
- Waza usage in CSA Workbench — https://github.com/DanGiannone1/csa-workbench/blob/master/testing/skill-evals.md
- Navigation Agent skill under test — `../Navigation/backend/skills/ida_agent/SKILL.md`

---

## 2. Suite Components

An evaluation run is defined by four inputs.

| Component | Location | Purpose |
|---|---|---|
| Skill definition | `../Navigation/backend/skills/ida_agent/SKILL.md` | The production skill under test. Read only; never modified by Waza. |
| Suite configuration | `waza-suite/ida-agent/eval.yaml` | Model, executor, skill path, mocked tools, and scoring metrics. |
| Task definitions | `waza-suite/ida-agent/tasks/` | One YAML file per test case: the prompt and its pass/fail rules. |
| Waza binary | `tools/waza/v0.38.3/waza.exe` | Pinned version. Excluded from source control; see Section 6. |

### 2.1 Mocked Tools

The `mcp_mocks` block in `eval.yaml` defines tools that present a realistic interface to the model
while returning predetermined responses.

References: https://github.com/DanGiannone1/csa-workbench/blob/master/testing/skill-evals.md

```yaml
mcp_mocks:
  - name: ida
    tools:
      lookup_client_engagement:
        description: Resolve a client or engagement name to its IDs.
        input_schema:
          type: object
          properties: { query: { type: string } }
          required: [query]
        responses:
          - match: { query: Acme Corp }                          # exact argument match, evaluated first
            return: '{"client_id": "C001", "engagement_id": "E042", ...}'
          - match_schema: { type: object, required: [query] }    # fallback for any other input
            return: '{"error": "No engagement found"}'
```

Waza serves these definitions through an MCP server, so the agent issues genuine tool calls and
receives the configured response instead of live data.

### 2.2 Task Definitions

Each task pairs a prompt with the criteria that determine whether the run passed.


References: https://github.com/DanGiannone1/csa-workbench/blob/master/testing/skill-evals.md

```yaml
id: WAZA-IDA-1-nav-direct-trigger
inputs:
  prompt: Go to the workplan for Acme Corp.
expected:
  behavior: { max_tool_calls: 4 }                 # upper bound to catch runaway tool loops
graders:
  - type: tool_constraint
    name: nav_tools_only
    config:
      expect_tools:                               # required tool calls
        - { tool: ".*lookup_client_engagement$" }
        - { tool: ".*navigate$" }
      reject_tools:                               # disallowed tool calls
        - { tool: ".*check_access$" }
        - { tool: ".*list_capabilities$" }
```

---

## 3. Execution Flow

```mermaid
flowchart TD
    A["waza run eval.yaml"] --> B["Parse eval.yaml<br/>expand tasks: - tasks/*.yaml"]
    B --> C["Load SKILL.md from skill_directories"]
    C --> D["Start mock MCP server<br/>from mcp_mocks"]
    D --> E["Launch executor<br/>copilot-sdk / claude-sonnet-4.6"]
    E --> F["FOR EACH TASK"]
    F --> G["New session:<br/>host system prompt + SKILL.md body<br/>+ mock tool definitions"]
    G --> H["Send inputs.prompt"]
    H --> I["Agent reasons, invokes mock tools,<br/>receives configured responses, replies"]
    I --> J["Record transcript:<br/>tool calls, arguments, final answer"]
    J --> K{"Grader type"}
    K -->|tool_constraint| L["Deterministic check:<br/>match tool names in transcript"]
    K -->|prompt| M["LLM judge reviews transcript<br/>against a rubric"]
    L --> N["Score task"]
    M --> N
    N --> O{"More tasks?"}
    O -->|yes| F
    O -->|no| P["Aggregate weighted metrics<br/>tool_selection 0.7 / no_tool_on_smalltalk 0.3"]
    P --> Q["Write waza.json and transcripts<br/>print summary"]
```

### 3.1 Stage Detail

1. **Parse.** Waza reads `eval.yaml`, expands the `tasks: - tasks/*.yaml` glob into individual task
   files, and validates the schema. Configuration errors surface here, before any model is invoked.

2. **Load the skill.** `skill_directories` resolves to the production skill folder. With
   `inject_skill_body: true`, the full `SKILL.md` body is placed into the system prompt, matching
   the behaviour of `agent_runtime.py` in production rather than a lazy-load path that production
   does not use.

3. **Start the mock server.** Waza exposes `navigate`, `lookup_client_engagement`, `check_access`,
   `list_capabilities`, and the remaining mocked tools using the declared `input_schema`, so the
   model receives accurate tool signatures.

4. **Launch the executor.** `executor: copilot-sdk` runs the GitHub Copilot CLI as the host agent.
   The skill body is appended to that host's own system prompt rather than replacing it.

5. **Execute each task.** Every task runs in a new session, so no state carries between tasks.
   `trials_per_task: 1` performs a single attempt per task and `parallel: false` runs them
   sequentially.

6. **Record.** Each tool call, its arguments, the mocked response, and the final answer are written
   to a per-task transcript.

7. **Grade.** Two grader types are used:
   - `tool_constraint` — a deterministic, code-based check of recorded tool names against
     `expect_tools` and `reject_tools`. No model call is required. Used by tasks 1–5.
   - `prompt` — an LLM judge reviews the transcript against a rubric. Judgment-based, and therefore
     advisory. Used by task 6.

8. **Aggregate and publish.** Task scores feed the weighted `metrics` block. Waza then writes
   `waza.json` and the transcript directory, and prints a summary table.

### 3.2 Scope Boundaries

The suite deliberately does not:

- Start the FastAPI backend or execute production tool code
- Query a database or verify persisted state
- Validate tool *arguments* — only which tool was selected
- Confirm that the user interface navigated

---

## 4. Running the Evaluation

Run the following from the `Testing-Waza/` directory. The first two commands are static checks and
do not invoke a model.

```powershell
# 1. Validate the skill file: schema, frontmatter, and token budget
tools\waza\v0.38.3\waza.exe check ..\Navigation\backend\skills\ida_agent --format json

# 2. Check task coverage against the capabilities declared in SKILL.md
tools\waza\v0.38.3\waza.exe spec verify ..\Navigation\backend\skills\ida_agent waza-suite\ida-agent\eval.yaml

# 3. Execute the suite (one model call per task)
cd waza-suite\ida-agent
..\..\tools\waza\v0.38.3\waza.exe run eval.yaml `
  --output ..\..\results\run-1\waza.json `
  --transcript-dir ..\..\results\run-1\transcripts `
  --interpret --no-cache
```

| Flag | Purpose |
|---|---|
| `--output` | Destination for the machine-readable results file |
| `--transcript-dir` | Destination for per-task transcripts, used for diagnosis |
| `--interpret` | Adds a plain-language summary for each result |
| `--no-cache` | Forces fresh model calls instead of reusing cached results |

A non-zero exit code indicates that one or more tasks did not pass. Because this suite is advisory,
a failure is a finding to investigate rather than a release blocker.

---

## 5. Interpreting Results

```
results/run-1/
  waza.json          Task-level pass/fail results and aggregated metrics
  transcripts/       One transcript per task
```

For any failing task, review the transcript rather than the summary file. The transcript shows the
tool calls in sequence, making it possible to distinguish between an incorrect tool selection, no
tool call at all, and a correct tool call with unexpected arguments.

A narrative walkthrough of the most recent run is available in
[RESULTS-08-04-2026.md](RESULTS-08-04-2026.md).

---

## 6. Results Dashboard

Waza includes an interactive web dashboard for exploring results without reading raw JSON. Start it
from the `Testing-Waza/` directory:

```powershell
.\tools\waza\v0.38.3\waza.exe serve --results-dir results
```

The dashboard opens automatically at `http://localhost:3000`.

`--results-dir` defaults to the current directory, so pointing it explicitly at `results` ensures
only the intended run data is loaded.

| Flag | Purpose |
|---|---|
| `--results-dir` | Directory to read result files from |
| `--port` | Alternative port if 3000 is already in use |
| `--no-browser` | Suppress automatic browser launch |

### 6.1 What the dashboard shows

**Overview** — Recent runs with pass rate and model, historical pass-rate trend, model comparison,
and the tasks that fail most often. Useful for answering whether routing quality has changed since
the last skill revision.

**Run details** — For a single run: every task with its pass/fail status, per-grader scores and
messages, and execution statistics including duration, token usage, and tool call counts. This is
the fastest way to identify which grader rejected a task, rather than only that the task failed.

**Trajectory viewer** — Two ways to inspect what the agent did:

- *Timeline view* — a waterfall visualisation where each tool call is a horizontal bar, colour-coded
  by status, with per-tool call counts in the header. Selecting a span opens a sidebar showing the
  arguments passed, the mocked response returned, and the duration. This is the quickest way to
  confirm whether the expected tool chain fired in the expected order.
- *Events view* — a linear transcript of every event in sequence, including turns, tool calls, and
  errors, each expandable for full detail.

**Compare** — Side-by-side comparison of two or more runs: pass rate, average duration, tool call
efficiency, which run passed each task, and per-grader scores. This is how to evaluate a skill
wording change or a different `config.model` value against a previous baseline.

**Trends** — Pass rate and duration over time, plus task coverage and model usage. Meaningful once
several runs have accumulated.

**Filter, search, and export** — Filter by status, tag, date range, or model; full-text search across
task names, grader messages, and transcripts; export to JSON, CSV, or PDF for sharing.

### 6.2 Live monitoring during a run

The dashboard streams progress while an evaluation is executing. Use two terminals, both starting
from `Testing-Waza/`:

```powershell
# Terminal 1 — start the dashboard
.\tools\waza\v0.38.3\waza.exe serve --results-dir results
```

```powershell
# Terminal 2 — run the suite; the dashboard updates as tasks complete
cd waza-suite\ida-agent
..\..\tools\waza\v0.38.3\waza.exe run eval.yaml `
  --output ..\..\results\run-2\waza.json `
  --transcript-dir ..\..\results\run-2\transcripts `
  --interpret --no-cache
```

### 6.3 Notes

- Cost figures shown in the dashboard are best-effort. They are taken from the Copilot SDK where
  reported, otherwise derived from a published rate table or a flat-rate estimate. Consult provider
  billing for authoritative figures.
- Do not use `--tcp-allow-remote`. It binds the server to all network interfaces with no
  authentication.

---

## 7. Installation

```powershell
# Download the pinned release
New-Item -ItemType Directory -Force -Path "tools\waza\v0.38.3" | Out-Null
Invoke-WebRequest -Uri "https://github.com/microsoft/waza/releases/download/v0.38.3/waza-windows-amd64.exe" -OutFile "tools\waza\v0.38.3\waza.exe"

# Verify the checksum
Get-FileHash "tools\waza\v0.38.3\waza.exe" -Algorithm SHA256
# Expected: b2f7c84dfd8df44a6eb962385b37976c59637c96f0a9b34cf7328e8ababc5b88

# Confirm the installation
tools\waza\v0.38.3\waza.exe --version
tools\waza\v0.38.3\waza.exe models
```

The `models` command requires an authenticated GitHub Copilot session. If it fails, run
`copilot login`.

### 7.1 Note on `waza init`

The `waza init` scaffolding command is intentionally not used. It generates a new skill from a
template, whereas this suite evaluates an existing production skill. The `eval.yaml` and task files
were authored to match the structure that `waza init` produces, with `skill_directories` pointing
to the production skill folder.

---

## 8. Troubleshooting

**`ParserError: Missing expression after unary operator '--'`**
The command was copied with Bash-style `\` line continuations. PowerShell uses a backtick
(`` ` ``). Replace the continuation characters, or place the command on a single line.

**The Waza executable is missing after download**
Some endpoint protection software quarantines newly downloaded executables. Confirm the file's
status in your security tooling before re-attempting the download, and verify the checksum
immediately after each download.

**A capability or help-oriented task fails despite a reasonable answer**
The Copilot CLI host applies its own system prompt, and the skill body is appended to it. For
prompts that overlap with the host's own self-description, the host's framing can take precedence.
This is an artefact of the evaluation harness; the production system prompt contains only a brief
instruction plus the skill body.

**A `prompt`-graded task fails but the transcript appears correct**
`prompt` graders rely on an LLM judge and can misclassify. Results from `tool_constraint` graders
are the deterministic signal in this suite.

**`No tasks in eval.yaml`**
Confirm that `tasks: - tasks/*.yaml` is present in `eval.yaml` and that the `tasks/` directory
contains `.yaml` files.

**`waza` is not recognised as a command**
The binary is not installed on the system `PATH`. Invoke it by relative path, for example
`.\tools\waza\v0.38.3\waza.exe serve`, as shown throughout this guide.

**The dashboard shows no results**
Confirm `--results-dir` points at the directory containing `waza.json`, and that the file is valid
JSON.

**The dashboard port is already in use**
Start it on an alternative port with `--port 3100`.

---

## 9. Repository Layout

```
Testing-Waza/
  README.md              This guide
  README-v1.md           Extended design rationale and background
  RESULTS-08-04-2026.md  Narrative of the most recent run
  waza-suite/ida-agent/
    eval.yaml            Suite configuration, mocked tools, metrics
    tasks/               Task definitions
  tools/waza/v0.38.3/    Pinned Waza binary (excluded from source control)
  results/run-1/         waza.json and transcripts
```

---

## 10. Further Reading

- [Waza documentation](https://microsoft.github.io/waza/getting-started/)
- [Writing eval specs](https://microsoft.github.io/waza/guides/eval-yaml/)
- [Validators and graders](https://microsoft.github.io/waza/guides/graders/)
- [Web dashboard](https://microsoft.github.io/waza/guides/dashboard/)
- [CLI reference](https://microsoft.github.io/waza/reference/cli/)
