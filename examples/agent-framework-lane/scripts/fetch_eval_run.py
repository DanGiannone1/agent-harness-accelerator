"""Download the output items of an existing Foundry evaluation run.

`foundry_eval.py` saves results only for runs it created itself. This fetches a
run that already exists in a Foundry project -- including one created by someone
else -- so its scores can be summarised beside the local `harness_pass` verdict.

    python scripts/fetch_eval_run.py --run-name full-catalog-monday-full-20260725T1737Z \\
        --endpoint https://<account>.services.ai.azure.com/api/projects/<project>

Omit --endpoint to use FOUNDRY_PROJECT_ENDPOINT from .env. Reading a run in
another person's project requires an RBAC role on that project.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)

RESULTS_DIR = Path(__file__).resolve().parent.parent / ".foundry" / "results"


def find_run(openai_client, run_name: str | None, eval_id: str | None, run_id: str | None):
    if eval_id and run_id:
        return eval_id, openai_client.evals.runs.retrieve(run_id=run_id, eval_id=eval_id)

    eval_ids = [eval_id] if eval_id else [item.id for item in openai_client.evals.list()]
    for candidate in eval_ids:
        for run in openai_client.evals.runs.list(eval_id=candidate):
            if run.name == run_name or run.id == run_name:
                return candidate, run
    return None, None


def main() -> int:
    parser = argparse.ArgumentParser(description="Download output items for an existing Foundry eval run")
    parser.add_argument("--run-name", help="Run name shown in the Evaluations dashboard.")
    parser.add_argument("--eval-id", help="Skip the search when the eval id is known.")
    parser.add_argument("--run-id", help="Skip the search when the run id is known.")
    parser.add_argument("--endpoint", help="Foundry project endpoint. Defaults to FOUNDRY_PROJECT_ENDPOINT.")
    parser.add_argument("--out", help="Output path. Defaults to .foundry/results/<run name>.json")
    parser.add_argument("--list", action="store_true", help="List available runs and exit.")
    arguments = parser.parse_args()

    if not arguments.list and not (arguments.run_name or (arguments.eval_id and arguments.run_id)):
        raise SystemExit("give --run-name, or both --eval-id and --run-id, or --list")

    endpoint = arguments.endpoint or os.environ.get("FOUNDRY_PROJECT_ENDPOINT")
    if not endpoint:
        raise SystemExit("no endpoint: pass --endpoint or set FOUNDRY_PROJECT_ENDPOINT")
    print(f"project: {endpoint}")

    with (
        DefaultAzureCredential() as credential,
        AIProjectClient(endpoint=endpoint, credential=credential) as project_client,
        project_client.get_openai_client() as openai_client,
    ):
        if arguments.list:
            for item in openai_client.evals.list():
                print(f"\neval {item.id}  {item.name}")
                for run in openai_client.evals.runs.list(eval_id=item.id):
                    print(f"  run {run.id}  {run.status:<10} {run.name}")
            return 0

        eval_id, run = find_run(openai_client, arguments.run_name, arguments.eval_id, arguments.run_id)
        if run is None:
            raise SystemExit(f"run not found in this project: {arguments.run_name}")
        print(f"eval id: {eval_id}\nrun id:  {run.id}\nstatus:  {run.status}")

        output_items = list(openai_client.evals.runs.output_items.list(run_id=run.id, eval_id=eval_id))
        target = Path(arguments.out) if arguments.out else RESULTS_DIR / f"{run.name}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps([item.model_dump() for item in output_items], indent=2, default=str),
            encoding="utf-8",
        )
        print(f"rows:    {len(output_items)}\nresults: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
