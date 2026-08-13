"""Azure OpenAI model builder.

IMDS fix: DefaultAzureCredential(exclude_managed_identity_credential=True)
  Prevents IMDS probe crash on local dev when OTel instruments requests globally.
"""
from __future__ import annotations

import os

from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from langchain_openai import AzureChatOpenAI

from src.services.config import ModelCfg


def build_azure_model(model_cfg: ModelCfg) -> AzureChatOpenAI:
    """Build an AzureChatOpenAI instance for a given ModelCfg."""
    endpoint = os.environ.get("AZURE_ENDPOINT", "").rstrip("/")
    if endpoint.endswith("/openai"):
        endpoint = endpoint[: -len("/openai")]

    token_provider = get_bearer_token_provider(
        DefaultAzureCredential(exclude_managed_identity_credential=True),
        "https://cognitiveservices.azure.com/.default",
    )
    return AzureChatOpenAI(
        azure_endpoint=endpoint,
        azure_deployment=model_cfg.deployment,
        api_version=model_cfg.api_version,
        azure_ad_token_provider=token_provider,
        temperature=0,
        streaming=True,
    )
