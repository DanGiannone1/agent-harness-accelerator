"""Shared navigation tools.

All 6 tools are available in a single list (ALL_TOOLS) — the model has access
to all of them and self-routes via the merged Skill.md rather than being
restricted to a subset per intent.
"""
from __future__ import annotations

import json

from langchain_core.tools import tool

# ── Route catalog ─────────────────────────────────────────────────────────

_ROUTE_CATALOG: dict[str, str] = {
    "workplan":       "/engagement/{engagement_id}/workplan",
    "irl":            "/engagement/{engagement_id}/irl",
    "entity_details": "/entity/{entity_type}/{entity_id}",
    "documents":      "/engagement/{engagement_id}/documents",
    "home":           "/home",
    "risk":           "/engagement/{engagement_id}/risk",
    "work_area":      "/work-area/{work_area_id}",
    "team":           "/engagement/{engagement_id}/team",
}


# ── Tool definitions ──────────────────────────────────────────────────────

@tool
def navigate(route: str, params: dict | None = None) -> str:
    """Navigate to a named route in the IDA application.

    Args:
        route:  Route name (workplan | irl | entity_details | documents |
                home | risk | work_area | team).
        params: Optional dict of route parameters (engagement_id, entity_type, etc.).
    """
    params   = params or {}
    template = _ROUTE_CATALOG.get(route)
    if not template:
        return f"ERROR: Unknown route '{route}'. Available: {', '.join(_ROUTE_CATALOG)}"
    try:
        return f"[NAVIGATE] -> {template.format(**params)}"
    except KeyError as e:
        return f"ERROR: Missing required parameter {e} for route '{route}'."


@tool
def lookup_client_engagement(query: str) -> str:
    """Resolve a client or engagement name to its IDs.

    Args:
        query: Natural-language name — e.g. "Acme Corp" or "Q3 Audit 2025".
    """
    q = query.lower()
    if "acme" in q:
        return json.dumps({"client_id": "C001", "engagement_id": "E042",
                           "name": "Acme Corp — Q3 Audit 2025"})
    if "contoso" in q:
        return json.dumps({"client_id": "C002", "engagement_id": "E099",
                           "name": "Contoso — Annual Review"})
    return json.dumps({"error": f"No engagement found for '{query}'"})


@tool
def lookup_work_area(query: str) -> str:
    """Resolve a work-area name or number to its ID.

    Args:
        query: Work area name or number — e.g. "WA-3" or "revenue testing".
    """
    q = query.lower()
    if "revenue" in q or "wa-3" in q:
        return json.dumps({"work_area_id": "WA003", "name": "Revenue Testing",
                           "engagement_id": "E042"})
    return json.dumps({"error": f"No work area found for '{query}'"})


@tool
def lookup_entity(query: str, entity_type: str = "generic") -> str:
    """Resolve an entity name to its ID.

    Args:
        query:       The entity name to look up.
        entity_type: Entity type hint — e.g. "client", "project", "engagement".
    """
    return json.dumps({"entity_id": f"ENT_{abs(hash(query)) % 9999:04d}",
                       "name": query, "type": entity_type})


@tool
def check_access(resource: str, user_context: str = "current_user") -> str:
    """Check whether the current user has access to a resource or route.

    Args:
        resource:     The route or feature name to check (e.g. "workplan", "risk").
        user_context: Optional user identifier or role context.
    """
    restricted = {"admin", "risk"}
    if resource.lower() not in restricted:
        return json.dumps({"has_access": True, "resource": resource,
                           "reason": "User has required role", "roles_needed": []})
    return json.dumps({
        "has_access": False,
        "resource": resource,
        "reason": "Missing required role",
        "roles_needed": ["Risk Assessor" if resource == "risk" else "Administrator"],
    })


@tool
def list_capabilities() -> str:
    """Return the full list of IDA navigation capabilities with example phrases."""
    return json.dumps({
        "navigation": {
            "description": "Navigate to any page in IDA",
            "example_phrases": ["go to workplan", "open IRL", "show entity details"],
            "available_routes": list(_ROUTE_CATALOG.keys()),
        },
        "access_check": {
            "description": "Check if you have permission to view a page",
            "example_phrases": ["can I see the risk page?", "do I have access to workplan?"],
        },
        "help": {
            "description": "List what this agent can do",
            "example_phrases": ["help", "what can you do?", "how do I navigate?"],
        },
    })


# ── All tools — given to the model directly, not scoped per intent ───────
# One flat list rather than a subset-per-skill mapping — the merged
# Skill.md guides the model on which tools to use for which requests.

ALL_TOOLS: list = [
    navigate,
    lookup_client_engagement,
    lookup_work_area,
    lookup_entity,
    check_access,
    list_capabilities,
]
