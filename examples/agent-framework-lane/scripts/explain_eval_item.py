"""Print judge reasons for one item so a divergence can be diagnosed, not guessed."""

from __future__ import annotations

import json
import sys
from pathlib import Path

path, wanted = Path(sys.argv[1]), sys.argv[2]
for item in json.loads(path.read_text(encoding="utf-8")):
    source = item.get("datasource_item") or {}
    if source.get("item_id") != wanted:
        continue
    print(f"=== {wanted}")
    print(f"query: {source.get('query')}")
    print(f"harness_pass: {source.get('harness_pass')}  expected_actions: {source.get('expected_actions')}")
    for result in item.get("results") or []:
        name = (result.get("name") or "?").split("-")[0]
        if result.get("passed"):
            continue
        sample = result.get("sample") or {}
        reason = ""
        for key in ("reason", "output", "output_text"):
            if sample.get(key):
                reason = str(sample[key])
                break
        if not reason:
            reason = json.dumps({k: v for k, v in result.items()
                                 if k not in ("sample", "name")}, default=str)
        print(f"\n--- {name} (FAIL)\n{reason[:700]}")
