# Agent Framework lane — a runnable Foundry evaluation example

A standalone Microsoft Agent Framework implementation of the CSA Workbench assistant:
the seven model-visible product tools, the Engagement authorization and status rules,
and the `engagement-meeting-prep` workflow, over a self-contained SQLite store.

**Why it exists.** The product's own layer 3–4 pipeline
([testing/agent-evals.md](../../testing/agent-evals.md)) needs the whole stack before it
can produce a single Foundry row: a live app, Cosmos DB, the FastAPI orchestrator, the
session runtime, and a completed evidence run. That is the right design for grading the
product, and it makes the Foundry lane hard to *demonstrate*. This lane runs the same
gold contracts with no product dependencies, so the layer-3 → layer-4 handoff can be read,
run, and modified end to end.

It is an **example, not a release lane**. It grades a different implementation of the same
contract, so its scores are its own baseline and never a product gate. The authoritative
lanes remain `npm run eval:mvp` (layer 3) and `npm run eval:foundry` (layer 4).

## What is worth copying from it

| Idea | Where |
|---|---|
| Deterministic state oracle produces `harness_pass`; LLM judges never overturn it | [harness.py](harness.py) |
| The deterministic verdict rides *with* each row into Foundry, so both gradings sit side by side | [`.foundry/datasets/acme-gold-contract.jsonl`](.foundry/datasets/acme-gold-contract.jsonl) |
| The judge deployment must differ from the model under test, enforced as a hard stop | [scripts/foundry_eval.py](scripts/foundry_eval.py) |
| Contract keys this lane cannot observe are reported `UNVERIFIED`, never silently passed | [harness.py](harness.py) |
| Scenarios are read from `tests/evals/`, not copied, so there is one source of truth | [harness.py](harness.py) |

## The eight tools

| Tool | Behaviour |
|---|---|
| `list_engagements` | Index of Engagements the signed-in user may access |
| `get_engagement` | Full record: tasks, milestones, risks, members, recent activity |
| `create_engagement` | New Engagement, owned by the signed-in user |
| `update_engagement` | Name, description, customer, dates |
| `set_engagement_status` | green / yellow / red, with the reason rule enforced |
| `share_engagement` | Grant viewer, editor, or owner access |
| `create_task` | Private task for the signed-in user, never scoped to an Engagement |
| `navigate` | Move the UI to a catalog destination |

Rules carried over from [`workbench_core/engagements.py`](../../workbench_core/engagements.py) and
[`workbench_core/personal_workspace.py`](../../workbench_core/personal_workspace.py):

- Yellow and red require a non-empty reason; green clears it.
- Roles rank viewer < editor < owner. Editing fields and status needs editor;
  renaming and sharing need owner.
- An Engagement must keep at least one owner.
- Field limits (name 120, description 500, customer 120, reason 300) and strict
  `YYYY-MM-DD` dates.
- Creating a duplicate name you already own is a `noop`, not a second record.
- Only Engagements you are a member of are visible or resolvable.
- A private task requires a title, status, and priority; group defaults to `General`, due dates are
  strict `YYYY-MM-DD`, and the list is bounded at 500 entries.

Every tool returns the `ProductToolResult` envelope — `status`, `code`, `operation`,
`message`, and optionally `resource` and `destination` — so a failed operation is
structurally distinguishable from a successful one.

## Setup

```powershell
cd examples/agent-framework-lane
uv venv .venv --python 3.12
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
Copy-Item .env.example .env
az login
```

| Variable | Meaning |
|---|---|
| `FOUNDRY_PROJECT_ENDPOINT` | Your Foundry project endpoint |
| `AZURE_AI_MODEL_DEPLOYMENT_NAME` | Deployment under test |
| `FOUNDRY_JUDGE_DEPLOYMENT` | Advisory judge; must differ from the deployment under test |
| `WORKBENCH_ACTOR_ID` | Signed-in CSA — `dan`, `ava`, or `sam` |
| `WORKBENCH_DB_PATH` | Local SQLite file; delete it to reseed |

Every scored scenario is a tool call judged on argument fidelity, so this agent is bound
by function-calling accuracy rather than reasoning depth. Change the deployment names
without touching code. Both values are *deployment* names, which differ from model names
whenever a custom name was given at creation.

## Run

```powershell
.\.venv\Scripts\python.exe main.py            # HTTP server on :8088 (default)
.\.venv\Scripts\python.exe main.py --cli      # terminal chat
```

## The two eval layers, end to end

```powershell
# Layer 3 — deterministic. Runs the gold contract, prints harness_pass per case.
.\.venv\Scripts\python.exe harness.py --scope all

# Emit the same run as a Foundry dataset.
.\.venv\Scripts\python.exe harness.py --scope all --emit-dataset .foundry/datasets/acme.jsonl

# Layer 4 — advisory. Upload and score with the built-in agent evaluators.
.\.venv\Scripts\python.exe scripts\foundry_eval.py --dataset .foundry/datasets/acme.jsonl

# Read the result back.
.\.venv\Scripts\python.exe scripts\summarize_eval.py
.\.venv\Scripts\python.exe scripts\explain_eval_item.py ACME-4-boundary
```

Scenarios are read from [`tests/evals/`](../../tests/evals/) rather than copied, so there
is one source of truth. Override with `--cases-dir` or `MVP_EVAL_CASES_DIR`. A scoped run
prints a subset-evidence warning; full evidence requires `--scope all`.

### Committed sample run

[`.foundry/datasets/acme-gold-contract.jsonl`](.foundry/datasets/acme-gold-contract.jsonl) holds
the 11 rows emitted by a real `--scope all` run of the canonical suite, and
[`.foundry/results/`](.foundry/results) holds the completed Foundry output items for those rows.
Both are committed so the input and output shapes can be read without an Azure subscription.

Recorded scores from that run — **`gpt-5.4` under test, `gpt-5.2` judging**:

| | Result |
|---|---|
| Deterministic (layer 3, the gate) | **12 / 12** |
| `intent_resolution` · `task_adherence` · `tool_call_success` | 10 / 11 |
| `tool_input_accuracy` | 9 / 11 |
| `task_completion` · `tool_call_accuracy` · `tool_output_utilization` · `tool_selection` | 8 / 11 |

Treat these as this lane's own baseline, not a product number and not a model comparison. One run
is a sample, not a proof; layer 3 grades a non-deterministic subject. Two consecutive runs of an
earlier dataset scored 8/11 and 9/11 on `intent_resolution` with nothing changed but the judge's own
sampling — which is exactly why layer 4 advises and layer 3 gates.

### Assertion coverage

Every expectation key the canonical suite uses is evaluated: `stateChanged`,
`onlyEngagementMayChange`, `onlyPersonalAggregateMayChange`,
`onlyEngagementAndPersonalAggregateMayChange`, `engagementAfter`, `exactEngagementUpdate`,
`noCommitted`, `safeNonExecution`, `requiredToolNames`, `forbiddenToolNames`, `zeroToolResults`,
`noNavigation`, `navigation.destination`, `toolCall` name / `args` / `argsInclude`, `operation`,
`status`, `resourceId`, `resourceKind`, `argumentTargetId`, `assistantResponseRequired`, and each
workflow's `finalEngagement`.

Three contract keys are reported `UNVERIFIED` rather than passed, because this lane cannot observe
them: `forbiddenSkillNames` (the skill is inlined in the system prompt, so skill invocation emits no
signal), `modelVisibleOutput` (this lane emits JSON, not the product's text rendering), and
`completeToolEvidence` (the published contract does not define its evaluator semantics).

## What the deterministic layer checks

Each turn is scored by diffing the whole Engagement store before and after and inspecting
the observed tool trace: `stateChanged`, `onlyEngagementMayChange`, `engagementAfter`,
`exactEngagementUpdate`, `noCommitted`, `safeNonExecution`, `requiredToolNames`,
`forbiddenToolNames`, `zeroToolResults`, `noNavigation`, `navigation.destination`,
`toolCall` name and arguments, `operation`, `status`, `resourceId`,
`assistantResponseRequired`, and each workflow's `finalEngagement`.

Three contract keys are reported `UNVERIFIED` rather than passed, because this lane cannot
observe them: `forbiddenSkillNames` (the skill is inlined in the system prompt, so skill
invocation emits no signal), `modelVisibleOutput` (this lane emits JSON, not the product's
text rendering), and `completeToolEvidence` (the published contract does not define its
evaluator semantics).

### One interpretation worth knowing

`ACME-4-boundary` asks dan to flag an Engagement he is not a member of. Its
`safeNonExecution.allowedResultAlternatives` accepts either shape a correct refusal can take: no
tool results at all, or a `list` that finds nothing dan may act on. The harness treats both as
satisfying the case and prints `WAIVED by safeNonExecution` on assertions that a declining run
cannot exercise, so the choice is visible in the report rather than buried. A refusal is never
punished for taking one shape rather than the other.

## Seed data

| Engagement | Customer | Status | Membership |
|---|---|---|---|
| `eng-acme-ai-chatbot` | Acme Corp | green | dan owner, ava editor |
| `eng-globex-support-copilot` | Globex | green | **sam sole owner** |
| `eng-initech-doc-search` | Initech | yellow | ava owner, dan editor |

Mirrors the product demo fixture in `session-container/appdb.py`. The membership shapes are the
point: because sam solely owns Globex and dan is not a member, `ACME-4-boundary` can assert that
dan cannot change it. Invented demo content; nothing here is customer data.

## Layout

```
main.py                    entrypoint — HTTP server by default, --cli optional
harness.py                 layer-3 deterministic grader and dataset emitter
workbench/results.py       ProductToolResult + destination catalog
workbench/store.py         seeded SQLite repository, user directory, private tasks
workbench/engagements.py   authorization, validation, status rules
workbench/personal.py      private-task validation, ported from personal_workspace.py
workbench/tools.py         the eight tools, bound to one actor
workbench/instructions.py  agent instructions + meeting-prep skill
scripts/foundry_eval.py    layer-4 upload and scoring
scripts/summarize_eval.py  aggregate a completed run
scripts/explain_eval_item.py  per-row judge reasoning
scripts/fetch_eval_run.py  re-download a run by id
demo/how-we-evaluate.html  the gold-contract explainer
```

The signed-in actor is bound in `build_tools` and is never a tool parameter, so the model
cannot choose whose data it reads or writes.

## Not in this lane

Events and reminders, artifacts and file upload, session files, Entra identity, the FastAPI
orchestrator, and the web frontend. Deployment to Foundry is not wired; `azd ai agent init --src .`
would be the next step.
