# Agent instructions — Agent Framework example lane

Read the repository [AGENTS.md](../../AGENTS.md) and the governance it names before working
here. This file adds only the boundaries specific to this directory.

## What this lane is

An example, not a release lane. It exists to make the layer 3–4 evaluation handoff runnable
without the product stack. Its scores are its own baseline and never gate the product; the
authoritative lanes are `npm run eval:mvp` and `npm run eval:foundry`.

## Boundaries

- The tool contract mirrors the product. `workbench/engagements.py`, `workbench/personal.py` and
  `workbench/results.py` are ports of [`workbench_core/`](../../workbench_core). Keep them
  behaviourally identical; if a product rule needs to change, change it in `workbench_core/`
  first and port it here.
- Scenarios are read from [`tests/evals/`](../../tests/evals), never copied into this
  directory. One source of truth.
- The signed-in actor is bound in `build_tools`, never taken as a tool argument. Do not add
  an actor parameter to any tool.
- The advisory judge deployment must differ from the deployment under test. That check is a
  hard stop in `scripts/foundry_eval.py`; do not soften it to a warning.
- Contract keys this lane cannot observe are reported `UNVERIFIED`. Do not mark them passed.
- HTTP server mode is the default entrypoint. Keep it that way so the same command serves
  the Agent Inspector locally and a Foundry hosted deployment.
