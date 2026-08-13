"""Agent runtime — IDA Navigation Agent.

Builds the agent on the real `deepagents.create_deep_agent()` runtime. See
README.md §6 for why each feature below is used, and which ones are
deliberately deferred for this version.
"""
from __future__ import annotations

from dataclasses import dataclass

from deepagents import create_deep_agent
from deepagents.middleware._tool_exclusion import _ToolExclusionMiddleware
from langchain_openai import AzureChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver

from src.constants import SKILLS_DIR
from src.services.config import AgentConfig, ModelCfg
from src.services.model_builder import build_azure_model
from src.skills.shared.tools import ALL_TOOLS

# Built-in deepagents tools not relevant to a navigation-only agent — the
# model's tool surface should be a deliberate allow-list, not "whatever the
# framework happens to attach". `read_file` is deliberately NOT excluded —
# it's how skills= progressive-disclosure loading works.
EXCLUDED_BUILTINS = frozenset(
    {"write_todos", "task", "execute", "ls", "write_file", "edit_file", "glob", "grep"}
)

AGENT_BASE = """\
You are the IDA Navigation Agent. Use the tools available to you.
Only respond to the user after you have completed the required tool calls.
"""


def _skill_body(skill_dir) -> str:
    """Read SKILL.md and strip its YAML front-matter.

    Why this exists despite skills= already being wired into create_deep_agent
    below: tested empirically that gpt-4o does not reliably call read_file to
    load the skill on its own, even with an explicit system-prompt instruction
    to do so — verified by a concrete miss (it skipped the skill's required
    "Shall I take you there?" wording after a granted access check). skills=
    stays wired because it's the real mechanism and the infrastructure
    genuinely works when exercised — but for correctness, the skill body is
    also eagerly included here as a guarantee. Worth revisiting once there's
    more than one skill and progressive disclosure has an actual multi-skill
    scenario to prove out — see README.md, Known limitations.
    """
    skill_md = skill_dir / "SKILL.md"
    text = skill_md.read_text(encoding="utf-8")
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4:].lstrip("\n")
    return text


@dataclass
class AgentHandle:
    """Everything a request handler needs: the compiled graph + metadata for tracing."""
    agent: object          # CompiledStateGraph from create_deep_agent
    model_cfg: ModelCfg
    checkpointer: InMemorySaver


def build_agent() -> AgentHandle:
    """Build the single process-lifetime deep agent. Called once from FastAPI's lifespan."""
    cfg = AgentConfig()
    model_cfg: ModelCfg = cfg.default_model
    model: AzureChatOpenAI = build_azure_model(model_cfg)
    checkpointer = InMemorySaver()

    skill_dir = SKILLS_DIR / "ida_agent"
    system_prompt = AGENT_BASE + "\n\n" + _skill_body(skill_dir)

    agent = create_deep_agent(
        model=model,
        tools=ALL_TOOLS,
        system_prompt=system_prompt,
        middleware=[_ToolExclusionMiddleware(excluded=EXCLUDED_BUILTINS)],
        checkpointer=checkpointer,
        skills=[str(skill_dir)],
    )

    return AgentHandle(agent=agent, model_cfg=model_cfg, checkpointer=checkpointer)
