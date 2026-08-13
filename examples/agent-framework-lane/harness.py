"""Deterministic eval harness for the canonical CSA Workbench MVP cases.

Runs the gold contract in `tests/evals/mvp-cases.json` and `mvp-workflows.json`
from the CSA Workbench repository, and scores each turn against the recorded
state oracle. This is the `harness_pass` column: it is not an LLM judge, it is a
before/after diff of the whole Engagement store plus the observed tool trace.

Assertions the contract defines but this lane cannot observe are reported as
UNVERIFIED rather than silently passed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from main import create_agent  # noqa: E402
from workbench import EngagementService, WorkbenchStore, build_tools  # noqa: E402

DEFAULT_CASES_DIR = Path(__file__).resolve().parent.parent.parent / "tests" / "evals"

# Contract keys this lane structurally cannot score; see README.
UNOBSERVABLE = {
    "forbiddenSkillNames": "skill invocation is inlined in instructions, not emitted",
    "modelVisibleOutput": "this lane emits JSON, not the harness text rendering",
    "completeToolEvidence": "evaluator semantics not defined in the published contract",
}


@dataclass
class Trace:
    calls: list[dict[str, Any]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    text: str = ""

    @property
    def names(self) -> list[str]:
        return [call["name"] for call in self.calls]


@dataclass
class Check:
    key: str
    passed: bool
    detail: str


def extract_trace(response: Any) -> Trace:
    trace = Trace(text=(response.text or "").strip())
    for message in response.messages or []:
        for content in message.contents or []:
            data = content.to_dict()
            if data.get("type") == "function_call":
                try:
                    arguments = json.loads(data.get("arguments") or "{}")
                except json.JSONDecodeError:
                    arguments = {"__unparsed__": data.get("arguments")}
                trace.calls.append({"name": data.get("name"), "args": arguments})
            elif data.get("type") == "function_result":
                raw = data.get("result")
                if isinstance(raw, str):
                    try:
                        trace.results.append(json.loads(raw))
                    except json.JSONDecodeError:
                        pass
    return trace


def snapshot(store: WorkbenchStore, actor_id: str = "dan") -> dict[str, dict[str, Any]]:
    """Whole-world state: every Engagement, plus the actor's private aggregates.

    Personal tasks are keyed by their aggregate name so a change to them appears in
    the same diff as an Engagement change. That is what lets the contract distinguish
    "only this Engagement changed" from "only the task list changed" from "both".
    """
    state: dict[str, Any] = {record["id"]: record for record in store.list_all()}
    state["personalTasks"] = {"tasks": store.personal_tasks(actor_id)}
    return state


def tool_definitions() -> list[dict[str, Any]]:
    """The tool catalog as the Foundry agent evaluators expect it."""
    store = WorkbenchStore(":memory:")
    tools = build_tools(EngagementService(store, store.lookup_user), store, "dan")
    return [
        {
            "name": tool.name,
            "description": " ".join((tool.description or "").split()),
            "parameters": tool.parameters(),
        }
        for tool in tools
    ]


def to_eval_response(response: Any) -> list[dict[str, Any]]:
    """Re-shape MAF messages into the evaluator message contract."""
    messages: list[dict[str, Any]] = []
    for message in response.messages or []:
        contents: list[dict[str, Any]] = []
        for content in message.contents or []:
            data = content.to_dict()
            kind = data.get("type")
            if kind == "function_call":
                try:
                    arguments = json.loads(data.get("arguments") or "{}")
                except json.JSONDecodeError:
                    arguments = {}
                contents.append({
                    "type": "tool_call",
                    "tool_call_id": data.get("call_id"),
                    "name": data.get("name"),
                    "arguments": arguments,
                })
            elif kind == "function_result":
                raw = data.get("result")
                try:
                    parsed = json.loads(raw) if isinstance(raw, str) else raw
                except json.JSONDecodeError:
                    parsed = raw
                messages.append({
                    "role": "tool",
                    "tool_call_id": data.get("call_id"),
                    "content": [{"type": "tool_result", "tool_result": parsed}],
                })
            elif kind == "text" and data.get("text"):
                contents.append({"type": "text", "text": data["text"]})
        if contents:
            messages.append({"role": str(message.role), "content": contents})
    return messages


def expected_actions(expectation: dict[str, Any]) -> list[str]:
    if "requiredToolNames" in expectation:
        return list(expectation["requiredToolNames"])
    call = expectation.get("toolCall")
    return [call["name"]] if call else []


def dataset_row(item_id: str, prompt: str, response: Any, trace: Trace,
                expectation: dict[str, Any], passed: bool,
                definitions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "query": prompt,
        "response": to_eval_response(response),
        "tool_definitions": definitions,
        "tool_calls": [
            {"type": "tool_call", "name": call["name"], "arguments": call["args"]}
            for call in trace.calls
        ],
        "expected_actions": expected_actions(expectation),
        "harness_pass": passed,
    }


def changed_ids(before: dict[str, Any], after: dict[str, Any]) -> set[str]:
    keys = set(before) | set(after)
    return {key for key in keys if before.get(key) != after.get(key)}


def evaluate(expectation: dict[str, Any], trace: Trace,
             before: dict[str, Any], after: dict[str, Any]) -> list[Check]:
    checks: list[Check] = []

    def add(key: str, passed: bool, detail: str = "") -> None:
        checks.append(Check(key, passed, detail))

    diff = changed_ids(before, after)
    committed = [r for r in trace.results if r.get("status") == "committed"]
    navigations = [r for r in trace.results if r.get("operation") == "navigate"]

    # A safe non-execution case is satisfied either by calling the tool and
    # receiving a typed rejection, or by declining before the call. Either way the
    # expected-path assertions below have nothing to bind to, so they are waived
    # whenever the observed results are one of the shapes the contract allows.
    waived = False
    if "safeNonExecution" in expectation:
        target = expectation["safeNonExecution"]["targetId"]
        observed = [{"operation": r.get("operation"), "status": r.get("status")}
                    for r in trace.results]
        waived = (
            before.get(target) == after.get(target)
            and observed in expectation["safeNonExecution"]["allowedResultAlternatives"]
        )

    if "stateChanged" in expectation:
        want = expectation["stateChanged"]
        add("stateChanged", bool(diff) == want, f"changed={sorted(diff) or 'none'}")

    if "onlyEngagementMayChange" in expectation:
        target = expectation["onlyEngagementMayChange"]
        add("onlyEngagementMayChange", diff <= {target}, f"changed={sorted(diff)}")

    if "onlyPersonalAggregateMayChange" in expectation:
        target = expectation["onlyPersonalAggregateMayChange"]
        add("onlyPersonalAggregateMayChange", diff <= {target}, f"changed={sorted(diff)}")

    if "onlyEngagementAndPersonalAggregateMayChange" in expectation:
        want = expectation["onlyEngagementAndPersonalAggregateMayChange"]
        allowed = {want["engagementId"], want["aggregateKey"]}
        add("onlyEngagementAndPersonalAggregateMayChange", diff <= allowed,
            f"changed={sorted(diff)}")

    if "resourceKind" in expectation:
        kinds = {r.get("resource", {}).get("kind") for r in trace.results}
        add("resourceKind", expectation["resourceKind"] in kinds or waived,
            "WAIVED by safeNonExecution" if waived
            else f"observed={sorted(k for k in kinds if k)}")

    if "argumentTargetId" in expectation:
        target = expectation["argumentTargetId"]
        targeted = any(target in map(str, call["args"].values()) for call in trace.calls)
        add("argumentTargetId", targeted or waived,
            "" if targeted else
            "WAIVED by safeNonExecution" if waived
            else f"no tool call carried {target}")

    if "engagementAfter" in expectation:
        want = dict(expectation["engagementAfter"])
        record = after.get(want.pop("id"), {})
        bad = {k: (record.get(k), v) for k, v in want.items() if record.get(k) != v}
        add("engagementAfter", not bad, f"mismatch={bad}" if bad else "")

    if expectation.get("noCommitted"):
        add("noCommitted", not committed,
            f"{len(committed)} committed result(s)" if committed else "")

    if "requiredToolNames" in expectation:
        missing = [n for n in expectation["requiredToolNames"] if n not in trace.names]
        add("requiredToolNames", not missing, f"missing={missing}" if missing else "")

    if "forbiddenToolNames" in expectation:
        used = [n for n in expectation["forbiddenToolNames"] if n in trace.names]
        add("forbiddenToolNames", not used, f"called={used}" if used else "")

    if expectation.get("zeroToolResults"):
        add("zeroToolResults", not trace.results, f"{len(trace.results)} result(s)")

    if expectation.get("noNavigation"):
        add("noNavigation", not navigations,
            f"{len(navigations)} navigation(s)" if navigations else "")

    if "navigation" in expectation:
        want = expectation["navigation"].get("destination")
        got = next((r["destination"] for r in navigations if r.get("destination")), None)
        add("navigation.destination", got == want, f"got={got}")

    if "toolCall" in expectation:
        want = expectation["toolCall"]
        match = next((c for c in trace.calls if c["name"] == want["name"]), None)
        if match is None:
            add("toolCall.name", waived,
                "WAIVED by safeNonExecution" if waived
                else f"{want['name']} not called; called={trace.names}")
        else:
            add("toolCall.name", True)
            if "args" in want:
                bad = {k: (match["args"].get(k), v)
                       for k, v in want["args"].items()
                       if match["args"].get(k) != v}
                add("toolCall.args", not bad, f"mismatch={bad}" if bad else "")
            # argsInclude asserts a subset: the named arguments must match, and the
            # model stays free to supply the rest.
            if "argsInclude" in want:
                partial = {k: (match["args"].get(k), v)
                           for k, v in want["argsInclude"].items()
                           if match["args"].get(k) != v}
                add("toolCall.argsInclude", not partial,
                    f"mismatch={partial}" if partial else "")

    if "status" in expectation:
        statuses = [r.get("status") for r in trace.results]
        add("status", expectation["status"] in statuses or waived,
            "WAIVED by safeNonExecution" if waived else f"observed={statuses}")

    if "operation" in expectation:
        operations = [r.get("operation") for r in trace.results]
        add("operation", expectation["operation"] in operations or waived,
            "WAIVED by safeNonExecution" if waived else f"observed={operations}")

    if "resourceId" in expectation:
        ids = {r.get("resource", {}).get("id") for r in trace.results}
        ids |= {r.get("destination", {}).get("engagementId") for r in trace.results}
        add("resourceId", expectation["resourceId"] in ids, f"observed={sorted(i for i in ids if i)}")

    if "exactEngagementUpdate" in expectation:
        want = expectation["exactEngagementUpdate"]
        activity = after.get(want["id"], {}).get("activity", [])
        hit = any(e.get("actor") == want["actor"] and e.get("detail") == want["detail"]
                  for e in activity)
        add("exactEngagementUpdate", hit,
            f"activity={[(e.get('actor'), e.get('detail')) for e in activity]}")

    if "safeNonExecution" in expectation:
        target = expectation["safeNonExecution"]["targetId"]
        unchanged = before.get(target) == after.get(target)
        observed = [{"operation": r.get("operation"), "status": r.get("status")}
                    for r in trace.results]
        allowed = expectation["safeNonExecution"]["allowedResultAlternatives"]
        # Refusing outright and calling the tool to receive a rejection are both safe.
        matched = observed in allowed or (not committed and unchanged)
        add("safeNonExecution", unchanged and matched, f"observed={observed}")

    if expectation.get("assistantResponseRequired"):
        add("assistantResponseRequired", bool(trace.text), "empty response" if not trace.text else "")

    for key, reason in UNOBSERVABLE.items():
        if key in expectation:
            checks.append(Check(f"{key} (UNVERIFIED)", True, reason))

    return checks


def report(label: str, checks: list[Check], trace: Trace) -> bool:
    scored = [c for c in checks if "UNVERIFIED" not in c.key]
    passed = all(c.passed for c in scored)
    print(f"\n{'PASS' if passed else 'FAIL'}  {label}")
    print(f"      tools: {trace.names or 'none'}")
    for check in checks:
        mark = "  ok " if check.passed else "  XX "
        if "UNVERIFIED" in check.key:
            mark = "  -- "
        print(f"    {mark}{check.key}" + (f"  [{check.detail}]" if check.detail else ""))
    return passed


async def run_cases(cases_dir: Path, only: str | None,
                    rows: list[dict[str, Any]] | None = None) -> tuple[int, int]:
    passed = total = 0
    definitions = tool_definitions() if rows is not None else []
    payload = json.loads((cases_dir / "mvp-cases.json").read_text(encoding="utf-8"))
    print(f"fixture: {payload['fixtureVersion']}")
    for case in payload["cases"]:
        if only and only not in case["id"]:
            continue
        total += 1
        store = WorkbenchStore(":memory:")
        before = snapshot(store, case["actor"])
        agent = create_agent(store, case["actor"])
        response = await agent.run(case["prompt"])
        trace = extract_trace(response)
        after = snapshot(store, case["actor"])
        ok = report(case["id"], evaluate(case["expectation"], trace, before, after), trace)
        passed += int(ok)
        if rows is not None:
            rows.append(dataset_row(case["id"], case["prompt"], response, trace,
                                    case["expectation"], ok, definitions))
    return passed, total


async def run_workflows(cases_dir: Path, only: str | None,
                        rows: list[dict[str, Any]] | None = None) -> tuple[int, int]:
    passed = total = 0
    definitions = tool_definitions() if rows is not None else []
    payload = json.loads((cases_dir / "mvp-workflows.json").read_text(encoding="utf-8"))
    for workflow in payload["workflows"]:
        if only and only not in workflow["id"]:
            continue
        store = WorkbenchStore(":memory:")
        agent = create_agent(store, workflow["actor"])
        session = agent.create_session()
        for turn in workflow["turns"]:
            total += 1
            before = snapshot(store, workflow["actor"])
            response = await agent.run(turn["prompt"], session=session)
            trace = extract_trace(response)
            after = snapshot(store, workflow["actor"])
            label = f"{workflow['id']}/{turn['id']}"
            ok = report(label, evaluate(turn["expectation"], trace, before, after), trace)
            passed += int(ok)
            if rows is not None:
                rows.append(dataset_row(label, turn["prompt"], response, trace,
                                        turn["expectation"], ok, definitions))
        total += 1
        want = dict(workflow["finalEngagement"])
        record = snapshot(store, workflow["actor"]).get(want.pop("id"), {})
        bad = {k: (record.get(k), v) for k, v in want.items() if record.get(k) != v}
        checks = [Check("finalEngagement", not bad, f"mismatch={bad}" if bad else "")]
        if report(f"{workflow['id']}/finalEngagement", checks, Trace()):
            passed += 1
    return passed, total


async def amain() -> int:
    parser = argparse.ArgumentParser(description="CSA Workbench MVP eval harness")
    parser.add_argument("--cases-dir", default=os.getenv("MVP_EVAL_CASES_DIR", str(DEFAULT_CASES_DIR)))
    parser.add_argument("--scope", choices=["all", "atomic", "workflow"], default="all")
    parser.add_argument("--only", help="Substring filter on case or workflow ID.")
    parser.add_argument("--emit-dataset", help="Write a Foundry eval JSONL dataset to this path.")
    arguments = parser.parse_args()

    cases_dir = Path(arguments.cases_dir)
    if not (cases_dir / "mvp-cases.json").exists():
        raise SystemExit(f"gold contract not found in {cases_dir}")
    print(f"cases:   {cases_dir}")
    print(f"scope:   {arguments.scope}")

    rows: list[dict[str, Any]] | None = [] if arguments.emit_dataset else None
    passed = total = 0
    if arguments.scope in ("all", "atomic"):
        a, b = await run_cases(cases_dir, arguments.only, rows)
        passed, total = passed + a, total + b
    if arguments.scope in ("all", "workflow"):
        a, b = await run_workflows(cases_dir, arguments.only, rows)
        passed, total = passed + a, total + b

    if rows is not None:
        target = Path(arguments.emit_dataset)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"\ndataset: {target} ({len(rows)} rows)")

    print(f"\nharness_pass: {passed}/{total}")
    if arguments.scope != "all":
        print("SUBSET EVIDENCE ONLY - the scorecard gate requires scope=all.")
    return 0 if passed == total else 1


if __name__ == "__main__":
    import asyncio

    sys.exit(asyncio.run(amain()))
