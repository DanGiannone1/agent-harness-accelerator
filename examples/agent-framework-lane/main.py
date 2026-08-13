"""CSA Workbench Assistant on Microsoft Agent Framework.

HTTP server mode is the default entrypoint, so the same command serves the
Foundry Toolkit Agent Inspector locally and a Foundry hosted deployment.
"""

from __future__ import annotations

import argparse
import asyncio
import os

from agent_framework import Agent
from agent_framework.foundry import FoundryChatClient, ResponsesHostServer
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

from workbench import INSTRUCTIONS, EngagementService, WorkbenchStore, build_tools

# Foundry sets these at runtime; local .env values must not override them.
load_dotenv(override=False)

AGENT_NAME = "csa-workbench-assistant"
DEFAULT_DB_PATH = ".workbench-state/workbench.db"


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(
            f"{name} is not set. Copy .env.example to .env and fill in your Foundry "
            f"project endpoint and model deployment name."
        )
    return value


def create_agent(store: WorkbenchStore, actor_id: str) -> Agent:
    """Build an agent bound to an explicit store and actor."""
    service = EngagementService(store, store.lookup_user)
    client = FoundryChatClient(
        project_endpoint=_required("FOUNDRY_PROJECT_ENDPOINT"),
        model=_required("AZURE_AI_MODEL_DEPLOYMENT_NAME"),
        credential=DefaultAzureCredential(),
    )
    return Agent(
        client=client,
        name=AGENT_NAME,
        description="Assistant for Cloud Solution Architect Engagement work in CSA Workbench.",
        instructions=INSTRUCTIONS,
        tools=build_tools(service, store, actor_id),
        # The hosting layer owns conversation history.
        default_options={"store": False},
    )


def build_agent() -> Agent:
    store = WorkbenchStore(os.getenv("WORKBENCH_DB_PATH", DEFAULT_DB_PATH))
    actor_id = os.getenv("WORKBENCH_ACTOR_ID", "dan").strip() or "dan"
    if store.lookup_user(actor_id) is None:
        raise SystemExit(f"WORKBENCH_ACTOR_ID '{actor_id}' is not a known user.")
    return create_agent(store, actor_id)


async def run_cli() -> None:
    agent = build_agent()
    session = agent.create_session()
    print(f"{AGENT_NAME} — type a request, or an empty line to quit.\n")
    while True:
        try:
            prompt = input("You: ").strip()
        except EOFError:
            break
        if not prompt:
            break
        response = await agent.run(prompt, session=session)
        print(f"\nAssistant: {response.text}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="CSA Workbench Assistant")
    parser.add_argument("--cli", action="store_true", help="Chat in the terminal instead of serving HTTP.")
    parser.add_argument("--server", action="store_true", help="Serve HTTP (the default).")
    arguments = parser.parse_args()

    if arguments.cli:
        asyncio.run(run_cli())
        return
    ResponsesHostServer(build_agent()).run()


if __name__ == "__main__":
    main()
