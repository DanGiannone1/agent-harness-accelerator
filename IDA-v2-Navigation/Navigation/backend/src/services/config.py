"""Agent configuration — reads appsettings.json (IDA v2 format)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from src.constants import APPSETTINGS_PATH


@dataclass
class ModelCfg:
    name:        str   # model key in ModelSelector.Models (e.g. "gpt-4o")
    deployment:  str   # resolved Azure deployment name
    api_version: str   # Azure OpenAI API version
    description: str
    provider:    str   # "AzureOpenAI"
    is_default:  bool = False


class AgentConfig:
    """Reads appsettings.json (IDA v2 pattern). One pipeline step: "agent"."""

    def __init__(self, path: Path = APPSETTINGS_PATH) -> None:
        raw = json.loads(path.read_text(encoding="utf-8"))
        selector   = raw.get("ModelSelector", {})
        models_raw = selector.get("Models", {})

        self.models: dict[str, ModelCfg] = {}
        for model_name, v in models_raw.items():
            cfg = v.get("Config", {})
            deployment  = cfg.get("azure_deployment", model_name)
            api_version = cfg.get("api_version", "2024-10-21")
            self.models[model_name] = ModelCfg(
                name=model_name,
                deployment=deployment,
                api_version=api_version,
                description=cfg.get("description", ""),
                provider=cfg.get("Provider", "AzureOpenAI"),
                is_default=v.get("Default", False),
            )

        self._pipeline = raw.get("Pipeline", {})
        self.agent     = raw.get("Agent", {})

    def model_for_step(self, step: str) -> ModelCfg:
        model_name = self._pipeline[step]["model"]
        return self.models[model_name]

    @property
    def default_model(self) -> ModelCfg:
        return self.model_for_step("agent")
