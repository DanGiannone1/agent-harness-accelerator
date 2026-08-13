"""Transport-neutral product tool results and the MVP destination catalog.

Mirrors the CSA Workbench `workbench_core/tool_protocol.py` contract so this
Microsoft Agent Framework lane emits the same structured outcomes as the
Deep Agents and Copilot SDK lanes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Mapping

DESTINATION_IDS = frozenset({
    "engagements", "engagement_overview", "engagement_tasks", "engagement_artifacts",
})
RESULT_STATUSES = frozenset({
    "committed", "resolved", "succeeded", "noop", "needs_confirmation", "ambiguous",
    "invalid", "not_found", "forbidden", "conflict", "failed",
})
_ENGAGEMENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


@dataclass(frozen=True)
class ProductToolResult:
    """Safe structured outcome emitted independently of model-visible text."""

    status: str
    code: str
    operation: str
    message: str = ""
    resource: Mapping[str, Any] | None = None
    destination: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.status not in RESULT_STATUSES:
            raise ValueError(f"unsupported tool result status: {self.status}")
        if not self.code:
            raise ValueError("tool result code is required")
        if not self.operation:
            raise ValueError("tool result operation is required")
        if self.resource is not None and not isinstance(self.resource, Mapping):
            raise ValueError("tool result resource must be an object")
        if self.destination is not None:
            if self.status not in {"committed", "resolved"}:
                raise ValueError("only committed or resolved results may carry a destination")
            validate_destination(self.destination)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "status": self.status,
            "code": self.code,
            "operation": self.operation,
            "message": self.message,
        }
        if self.resource is not None:
            result["resource"] = dict(self.resource)
        if self.destination is not None:
            result["destination"] = dict(self.destination)
        return result

    def emit(self) -> str:
        """Render the model-visible tool output."""
        return json.dumps(self.to_dict(), ensure_ascii=False, default=str)


def validate_destination(destination: Mapping[str, Any]) -> None:
    destination_id = destination.get("id")
    path = destination.get("path")
    if destination_id not in DESTINATION_IDS:
        raise ValueError("unknown destination id")
    if not isinstance(path, str):
        raise ValueError("destination path is required")
    engagement_id = destination.get("engagementId")
    scoped = destination_id in {"engagement_overview", "engagement_tasks", "engagement_artifacts"}
    if scoped != isinstance(engagement_id, str):
        raise ValueError("destination engagement shape is invalid")
    if scoped and not _ENGAGEMENT_ID_RE.fullmatch(engagement_id):
        raise ValueError("destination engagement ID is invalid")
    expected = {
        "engagements": "/engagements",
        "engagement_overview": f"/engagements/{engagement_id}",
        "engagement_tasks": f"/engagements/{engagement_id}/tasks",
        "engagement_artifacts": f"/engagements/{engagement_id}/artifacts",
    }[destination_id]
    if path != expected:
        raise ValueError("destination path does not match catalog")


def build_destination(destination_id: str, engagement_id: str | None) -> dict[str, Any]:
    """Build and validate a catalog destination, raising ValueError when invalid."""
    if destination_id == "engagements":
        destination = {"id": destination_id, "path": "/engagements"}
    else:
        if destination_id not in DESTINATION_IDS:
            raise ValueError("unknown destination id")
        if not isinstance(engagement_id, str) or not _ENGAGEMENT_ID_RE.fullmatch(engagement_id):
            raise ValueError("destination engagement ID is invalid")
        suffix = {"engagement_overview": "", "engagement_tasks": "/tasks",
                  "engagement_artifacts": "/artifacts"}[destination_id]
        destination = {
            "id": destination_id,
            "engagementId": engagement_id,
            "path": f"/engagements/{engagement_id}{suffix}",
        }
    validate_destination(destination)
    return destination
