"""Upload the harness dataset to Foundry and run the agent evaluators over it.

The local harness already produced the deterministic `harness_pass` verdict. This
script carries those rows into the Foundry Evaluations dashboard so the LLM judges
score the same turns side by side with it.

    python harness.py --scope all --emit-dataset .foundry/datasets/mvp.jsonl
    python scripts/foundry_eval.py --dataset .foundry/datasets/mvp.jsonl

The judge deployment is read from FOUNDRY_JUDGE_DEPLOYMENT and must differ from
AZURE_AI_MODEL_DEPLOYMENT_NAME, the deployment that produced the transcripts.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv
from openai.types.eval_create_params import DataSourceConfigCustom
from openai.types.evals.create_eval_jsonl_run_data_source_param import (
    CreateEvalJSONLRunDataSourceParam,
    SourceFileID,
)

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)

# The agent evaluators visible in the recorded csa-workbench-agent-eval-full run.
EVALUATORS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("intent_resolution", ("query", "response", "tool_definitions")),
    ("task_adherence", ("query", "response", "tool_definitions")),
    ("task_completion", ("query", "response", "tool_definitions")),
    ("tool_call_accuracy", ("query", "response", "tool_definitions", "tool_calls")),
    ("tool_input_accuracy", ("query", "response", "tool_definitions")),
    ("tool_selection", ("query", "response", "tool_definitions", "tool_calls")),
    ("tool_output_utilization", ("query", "response", "tool_definitions")),
    ("tool_call_success", ("response", "tool_definitions")),
)


def build_criteria(judge_deployment: str) -> list[dict]:
    criteria = []
    for name, fields in EVALUATORS:
        criteria.append({
            "type": "azure_ai_evaluator",
            "name": name,
            "evaluator_name": f"builtin.{name}",
            "data_mapping": {field: f"{{{{item.{field}}}}}" for field in fields},
            "initialization_parameters": {"deployment_name": judge_deployment},
        })
    return criteria


def resolve_judge() -> str:
    """Return the judge deployment, refusing to let it grade its own transcripts.

    A judge scoring output from the same deployment that produced it is not an
    independent second opinion, so this is a hard stop rather than a warning.
    """
    model_under_test = os.environ["AZURE_AI_MODEL_DEPLOYMENT_NAME"]
    judge = os.environ.get("FOUNDRY_JUDGE_DEPLOYMENT", "").strip()
    if not judge:
        raise SystemExit(
            "FOUNDRY_JUDGE_DEPLOYMENT is required: name a judge deployment that is "
            f"not the model under test ({model_under_test})."
        )
    if judge == model_under_test:
        raise SystemExit(
            f"FOUNDRY_JUDGE_DEPLOYMENT '{judge}' is the model under test; "
            "the advisory judge must be a different deployment."
        )
    return judge


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the harness dataset through Foundry evaluators")
    parser.add_argument("--dataset", required=True, help="JSONL emitted by harness.py --emit-dataset")
    parser.add_argument("--name", default="csa-workbench-maf", help="Short scenario name for the run.")
    arguments = parser.parse_args()

    dataset_path = Path(arguments.dataset)
    if not dataset_path.exists():
        raise SystemExit(f"dataset not found: {dataset_path}")
    rows = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line]
    local_pass = sum(1 for row in rows if row.get("harness_pass"))
    print(f"dataset:      {dataset_path} ({len(rows)} rows)")
    print(f"harness_pass: {local_pass}/{len(rows)} (deterministic, computed locally)")

    endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    judge_deployment = resolve_judge()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    print(f"model under test: {os.environ['AZURE_AI_MODEL_DEPLOYMENT_NAME']}")
    print(f"judge:            {judge_deployment}")

    with (
        DefaultAzureCredential() as credential,
        AIProjectClient(endpoint=endpoint, credential=credential) as project_client,
        project_client.get_openai_client() as openai_client,
    ):
        print("\nuploading dataset...")
        dataset = project_client.datasets.upload_file(
            name=f"{arguments.name}-eval-data-{timestamp}",
            version="1",
            file_path=str(dataset_path),
        )
        print(f"  dataset id: {dataset.id}")

        data_source_config = DataSourceConfigCustom({
            "type": "custom",
            "item_schema": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string"},
                    "query": {"type": "string"},
                    "response": {"type": "array"},
                    "tool_definitions": {"type": "array"},
                    "tool_calls": {"type": "array"},
                    "expected_actions": {"type": "array"},
                    "harness_pass": {"type": "boolean"},
                },
                "required": [],
            },
            "include_sample_schema": True,
        })

        print("creating evaluation...")
        evaluation = openai_client.evals.create(
            name=f"{arguments.name}-agent-eval",
            data_source_config=data_source_config,
            testing_criteria=build_criteria(judge_deployment),
        )
        print(f"  eval id: {evaluation.id}")

        print("starting run...")
        run = openai_client.evals.runs.create(
            eval_id=evaluation.id,
            name=f"{arguments.name}-{timestamp}",
            data_source=CreateEvalJSONLRunDataSourceParam(
                type="jsonl", source=SourceFileID(type="file_id", id=dataset.id)
            ),
        )
        print(f"  run id: {run.id}")

        while run.status not in ("completed", "failed"):
            time.sleep(5)
            run = openai_client.evals.runs.retrieve(run_id=run.id, eval_id=evaluation.id)
            print(f"  status: {run.status}")

        print(f"\nstatus:     {run.status}")
        print(f"report URL: {run.report_url}")
        if run.status != "completed":
            return 1

        results_dir = Path(__file__).resolve().parent.parent / ".foundry" / "results"
        results_dir.mkdir(parents=True, exist_ok=True)
        output_items = list(
            openai_client.evals.runs.output_items.list(run_id=run.id, eval_id=evaluation.id)
        )
        target = results_dir / f"{arguments.name}-{timestamp}.json"
        target.write_text(
            json.dumps([item.model_dump() for item in output_items], indent=2, default=str),
            encoding="utf-8",
        )
        print(f"results:    {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
