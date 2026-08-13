"""CSA Workbench product core for the Microsoft Agent Framework lane."""

from .engagements import EngagementService, Outcome
from .instructions import INSTRUCTIONS, MEETING_PREP_SKILL
from .results import ProductToolResult, build_destination
from .store import WorkbenchStore
from .tools import build_tools

__all__ = [
    "EngagementService",
    "Outcome",
    "INSTRUCTIONS",
    "MEETING_PREP_SKILL",
    "ProductToolResult",
    "build_destination",
    "WorkbenchStore",
    "build_tools",
]
