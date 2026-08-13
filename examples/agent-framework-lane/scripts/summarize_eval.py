"""Summarize a Foundry eval run: per-evaluator pass rate beside harness_pass.

Skipped evaluators return `passed: null` with `status: "skipped"` -- for example a
tool evaluator on a turn that made no tool calls. They are reported separately,
because counting them as failures materially overstates the failure rate.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

path = Path(sys.argv[1])
items = json.loads(path.read_text(encoding="utf-8"))

scored: dict[str, list[int]] = defaultdict(list)
skipped: dict[str, int] = defaultdict(int)
per_item: dict[str, dict[str, str]] = {}
harness: dict[str, bool] = {}

for item in items:
    source = item.get("datasource_item") or {}
    label = source.get("item_id", "?")
    harness[label] = bool(source.get("harness_pass"))
    per_item.setdefault(label, {})
    for result in item.get("results") or []:
        name = (result.get("name") or result.get("metric") or "?").split("-")[0]
        if result.get("passed") is None or result.get("status") == "skipped":
            skipped[name] += 1
            per_item[label][name] = "skip"
            continue
        passed = bool(result["passed"])
        scored[name].append(int(passed))
        per_item[label][name] = "pass" if passed else "FAIL"

print(f"{'evaluator':<26} {'scored':>10}  {'rate':>6}  skipped")
print("-" * 56)
for name in sorted(set(scored) | set(skipped)):
    marks = scored.get(name, [])
    rate = f"{100.0 * sum(marks) / len(marks):.0f}%" if marks else "n/a"
    tally = f"{sum(marks)}/{len(marks)}" if marks else "0/0"
    print(f"{name:<26} {tally:>10}  {rate:>6}  {skipped.get(name, 0)}")

print(f"\n{'item':<48} {'harness':>8}  judge failures (skips excluded)")
print("-" * 100)
for label in sorted(per_item):
    failing = sorted(n for n, state in per_item[label].items() if state == "FAIL")
    mark = "PASS" if harness.get(label) else "FAIL"
    print(f"{label:<48} {mark:>8}  {', '.join(failing) if failing else '-'}")
