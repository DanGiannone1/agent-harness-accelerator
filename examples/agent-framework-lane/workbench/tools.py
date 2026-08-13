"""The eight model-visible CSA Workbench product tools.

The signed-in actor is bound when the tools are built, never taken as a tool
argument, so the model cannot select whose data it reads or writes.
"""

from __future__ import annotations

from typing import Annotated, Any

from agent_framework import tool
from pydantic import Field

from .engagements import EngagementService, Outcome
from .personal import MAX_TASKS, PersonalWorkspaceError, task_values
from .results import ProductToolResult, build_destination

_ACTIVITY_TAIL = 5


def _message(outcome: Outcome, default: str) -> str:
    if outcome.errors:
        return "; ".join(f"{key}: {value}" for key, value in sorted(outcome.errors.items()))
    return default


def _code(outcome: Outcome) -> str:
    return outcome.code or f"engagement.{outcome.operation}.{outcome.status}"


def _summary(record: dict[str, Any], actor_id: str) -> dict[str, Any]:
    """The index projection: enough to pick an Engagement, not enough to brief on."""
    member = next(
        (item for item in record.get("members", []) if item.get("userId") == actor_id), None)
    open_tasks = [task for task in record.get("tasks", []) if task.get("status") == "open"]
    return {
        "id": record["id"],
        "kind": "engagement",
        "name": record.get("name", ""),
        "customer": record.get("customer", ""),
        "status": record.get("status", "green"),
        "statusNote": record.get("statusNote", ""),
        "targetDate": record.get("targetDate", ""),
        "yourRole": member.get("role") if member else None,
        "openTaskCount": len(open_tasks),
    }


def _detail(record: dict[str, Any], actor_id: str, resolve_user) -> dict[str, Any]:
    member = next(
        (item for item in record.get("members", []) if item.get("userId") == actor_id), None)
    members = []
    for entry in record.get("members", []):
        user = resolve_user(entry.get("userId", ""))
        members.append({
            "userId": entry.get("userId"),
            "role": entry.get("role"),
            "displayName": (user or {}).get("displayName", entry.get("userId")),
        })
    return {
        "id": record["id"],
        "kind": "engagement",
        "name": record.get("name", ""),
        "description": record.get("description", ""),
        "customer": record.get("customer", ""),
        "status": record.get("status", "green"),
        "statusNote": record.get("statusNote", ""),
        "startDate": record.get("startDate", ""),
        "targetDate": record.get("targetDate", ""),
        "yourRole": member.get("role") if member else None,
        "members": members,
        "tasks": record.get("tasks", []),
        "milestones": record.get("milestones", []),
        "risks": record.get("risks", []),
        "artifacts": record.get("artifacts", []),
        "recentActivity": record.get("activity", [])[-_ACTIVITY_TAIL:],
    }


def build_tools(service: EngagementService, store: Any, actor_id: str) -> list:
    """Bind the product tools to one signed-in actor."""

    def _resolve_user(user_id: str) -> dict[str, Any] | None:
        return store.lookup_user(user_id)

    def _mutation_result(outcome: Outcome, success_message: str) -> str:
        operation = outcome.operation
        if outcome.status == "committed":
            record = outcome.record or {}
            return ProductToolResult(
                status="committed", code=_code(outcome), operation=operation,
                message=success_message,
                resource=_detail(record, actor_id, _resolve_user),
                destination=build_destination("engagement_overview", record["id"]),
            ).emit()
        if outcome.status == "noop":
            return ProductToolResult(
                status="noop", code=_code(outcome), operation=operation,
                message="No change was needed; the Engagement already matched the requested state.",
                resource=_detail(outcome.record or {}, actor_id, _resolve_user),
            ).emit()
        return ProductToolResult(
            status=outcome.status, code=_code(outcome), operation=operation,
            message=_message(outcome, "The operation did not complete."),
            resource={"errors": outcome.errors} if outcome.errors else None,
        ).emit()

    @tool(approval_mode="never_require")
    def list_engagements() -> str:
        """List the Engagements the signed-in user may access.

        Returns an index only. Call get_engagement for the detail needed to brief
        on an Engagement.
        """
        outcome = service.list(actor_id)
        records = (outcome.record or {}).get("engagements", [])
        return ProductToolResult(
            status="succeeded", code="engagement.list.succeeded", operation="list",
            message=f"{len(records)} Engagement(s) accessible to the signed-in user.",
            resource={"engagements": [_summary(record, actor_id) for record in records]},
        ).emit()

    @tool(approval_mode="never_require")
    def get_engagement(
        engagement_id: Annotated[str, Field(
            description="Stable Engagement ID from list_engagements, e.g. eng-product-launch. "
                        "Never a display name.")],
    ) -> str:
        """Read one Engagement in full, including tasks, milestones, risks, and members."""
        outcome = service.get(actor_id, engagement_id)
        if outcome.status != "succeeded":
            return ProductToolResult(
                status="not_found", code=_code(outcome), operation="get",
                message=f"No Engagement '{engagement_id}' is visible to the signed-in user.",
            ).emit()
        return ProductToolResult(
            status="succeeded", code="engagement.get.succeeded", operation="get",
            message=f"Read Engagement '{(outcome.record or {}).get('name', engagement_id)}'.",
            resource=_detail(outcome.record or {}, actor_id, _resolve_user),
        ).emit()

    @tool(approval_mode="never_require")
    def create_engagement(
        name: Annotated[str, Field(description="Engagement name, at most 120 characters.")],
        description: Annotated[str, Field(description="Optional description.")] = "",
        customer: Annotated[str, Field(description="Optional customer name.")] = "",
        target_date: Annotated[str, Field(description="Optional target date as YYYY-MM-DD.")] = "",
    ) -> str:
        """Create a new Engagement owned by the signed-in user."""
        outcome = service.create(actor_id, {
            "name": name, "description": description,
            "customer": customer, "targetDate": target_date,
        })
        return _mutation_result(outcome, f"Created Engagement '{name}'.")

    @tool(approval_mode="never_require")
    def update_engagement(
        engagement_id: Annotated[str, Field(description="Stable Engagement ID.")],
        name: Annotated[str | None, Field(description="New name. Requires owner access.")] = None,
        description: Annotated[str | None, Field(description="New description.")] = None,
        customer: Annotated[str | None, Field(description="New customer name.")] = None,
        start_date: Annotated[str | None, Field(description="New start date as YYYY-MM-DD.")] = None,
        target_date: Annotated[str | None, Field(description="New target date as YYYY-MM-DD.")] = None,
    ) -> str:
        """Change an Engagement's delivery-record fields. Use set_engagement_status for status."""
        supplied = {
            key: value for key, value in (
                ("name", name), ("description", description), ("customer", customer),
                ("startDate", start_date), ("targetDate", target_date),
            ) if value is not None
        }
        if not supplied:
            return ProductToolResult(
                status="invalid", code="engagement.update.invalid", operation="update",
                message="No field was supplied to update.",
            ).emit()
        outcome = service.update(actor_id, engagement_id, supplied)
        return _mutation_result(outcome, f"Updated {', '.join(sorted(supplied))}.")

    @tool(approval_mode="never_require")
    def set_engagement_status(
        engagement_id: Annotated[str, Field(description="Stable Engagement ID.")],
        status: Annotated[str, Field(description="One of green, yellow, or red.")],
        note: Annotated[str, Field(
            description="The reason for the status, in the user's own words. Required for yellow "
                        "and red. Leave empty for green. Never invent a reason.")] = "",
    ) -> str:
        """Set an Engagement's status. Yellow and red are rejected without a reason."""
        outcome = service.set_status(actor_id, engagement_id, status, note)
        return _mutation_result(outcome, f"Status set to {status.strip().lower()}.")

    @tool(approval_mode="never_require")
    def share_engagement(
        engagement_id: Annotated[str, Field(description="Stable Engagement ID.")],
        user: Annotated[str, Field(description="User ID, email, or display name to share with.")],
        role: Annotated[str, Field(description="One of viewer, editor, or owner.")] = "viewer",
    ) -> str:
        """Grant another user access to an Engagement. Requires owner access."""
        outcome = service.share(actor_id, engagement_id, user, role)
        if outcome.status == "committed":
            return ProductToolResult(
                status="committed", code=_code(outcome), operation="share",
                message=f"Shared with {outcome.target_user_id} as {role.strip().lower() or 'viewer'}.",
                resource=_detail(outcome.record or {}, actor_id, _resolve_user),
            ).emit()
        return _mutation_result(outcome, "Shared.")

    @tool(approval_mode="never_require")
    def create_task(
        title: Annotated[str, Field(description="Task title, in the user's own words.")],
        priority: Annotated[str, Field(
            description="One of Low, Medium, or High.")] = "Medium",
        status: Annotated[str, Field(
            description="One of To do, In progress, Blocked, or Done.")] = "To do",
        group: Annotated[str, Field(description="Optional grouping label.")] = "General",
        due_date: Annotated[str, Field(
            description="Optional due date in YYYY-MM-DD form.")] = "",
        notes: Annotated[str, Field(description="Optional private notes.")] = "",
    ) -> str:
        """Create a private task for the signed-in user. Not an Engagement task."""
        try:
            values = task_values({
                "title": title, "status": status, "priority": priority,
                "group": group, "dueDate": due_date, "notes": notes,
            })
        except PersonalWorkspaceError as error:
            return ProductToolResult(
                status="invalid", code="task.invalid", operation="create_task",
                message=str(error),
            ).emit()
        if len(store.personal_tasks(actor_id)) >= MAX_TASKS:
            return ProductToolResult(
                status="invalid", code="task.limit", operation="create_task",
                message=f"tasks exceeds {MAX_TASKS} entries",
            ).emit()
        task = store.append_personal_task(actor_id, values)
        return ProductToolResult(
            status="committed", code="task.create.committed", operation="create_task",
            message=f"Task [{task['id']}] created.",
            resource={"id": task["id"], "kind": "task", **values},
        ).emit()

    @tool(approval_mode="never_require")
    def navigate(
        destination_id: Annotated[str, Field(
            description="One of engagements, engagement_overview, engagement_tasks, "
                        "engagement_artifacts.")],
        engagement_id: Annotated[str | None, Field(
            description="Stable Engagement ID. Required for every destination except "
                        "engagements.")] = None,
    ) -> str:
        """Move the user interface to a catalog destination."""
        if destination_id != "engagements":
            if not engagement_id:
                return ProductToolResult(
                    status="invalid", code="navigate.invalid", operation="navigate",
                    message=f"Destination '{destination_id}' requires an engagement_id.",
                ).emit()
            if service.get(actor_id, engagement_id).status != "succeeded":
                return ProductToolResult(
                    status="not_found", code="engagement.not_found", operation="navigate",
                    message=f"No Engagement '{engagement_id}' is visible to the signed-in user.",
                ).emit()
        try:
            destination = build_destination(destination_id, engagement_id)
        except ValueError as error:
            return ProductToolResult(
                status="invalid", code="navigate.invalid", operation="navigate",
                message=str(error),
            ).emit()
        return ProductToolResult(
            status="resolved", code="navigate.resolved", operation="navigate",
            message=f"Opened {destination['path']}.", destination=destination,
        ).emit()

    return [
        list_engagements, get_engagement, create_engagement, update_engagement,
        set_engagement_status, share_engagement, create_task, navigate,
    ]
