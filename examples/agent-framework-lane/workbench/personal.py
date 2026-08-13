"""Private per-user task workspace.

A port of the task half of the CSA Workbench `workbench_core/personal_workspace.py`
contract: the same field names, limits, enumerations, and required-field rules, so a
task created here is shaped exactly like one created by the product.

Only tasks are carried. The product also owns events and reminders; this lane needs
tasks because the canonical eval suite asserts on them, and carrying the rest would
add surface without adding evaluation coverage.
"""

from __future__ import annotations

from typing import Any

TASK_STATUSES = ("To do", "In progress", "Blocked", "Done")
TASK_PRIORITIES = ("Low", "Medium", "High")

MAX_TASKS = 500
MAX_TITLE_CHARS = 300
MAX_NOTES_CHARS = 4_000
MAX_GROUP_CHARS = 120

_TASK_FIELDS = ("title", "status", "priority", "group", "dueDate", "notes")


class PersonalWorkspaceError(ValueError):
    """A task value violated the contract."""


def _text(value: Any, field: str, limit: int, *, required: bool = False) -> str:
    text = "" if value is None else str(value).strip()
    if required and not text:
        raise PersonalWorkspaceError(f"{field} is required")
    if len(text) > limit:
        raise PersonalWorkspaceError(f"{field} exceeds {limit} characters")
    return text


def _enum(value: Any, field: str, allowed: tuple[str, ...]) -> str:
    text = "" if value is None else str(value).strip()
    match = next((option for option in allowed if option.lower() == text.lower()), None)
    if match is None:
        raise PersonalWorkspaceError(f"{field} must be one of {', '.join(allowed)}")
    return match


def _date(value: Any, field: str) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        return ""
    parts = text.split("-")
    if len(parts) != 3 or [len(p) for p in parts] != [4, 2, 2] or not all(p.isdigit() for p in parts):
        raise PersonalWorkspaceError(f"{field} must be in YYYY-MM-DD form")
    return text


def task_values(values: dict[str, Any]) -> dict[str, Any]:
    """Normalize and validate the fields of a new task.

    Mirrors `_task_values(..., creating=True)`: title, status and priority are
    required; group defaults to General; dueDate and notes default to empty.
    """
    unknown = sorted(set(values) - set(_TASK_FIELDS))
    if unknown:
        raise PersonalWorkspaceError(f"unknown field: {unknown[0]}")

    out: dict[str, Any] = {}
    for field in (f for f in _TASK_FIELDS if f in values):
        value = values[field]
        if field == "title":
            out[field] = _text(value, field, MAX_TITLE_CHARS, required=True)
        elif field == "notes":
            out[field] = _text(value, field, MAX_NOTES_CHARS)
        elif field == "group":
            out[field] = _text(value, field, MAX_GROUP_CHARS) or "General"
        elif field == "dueDate":
            out[field] = _date(value, field)
        else:
            out[field] = _enum(
                value, field, TASK_STATUSES if field == "status" else TASK_PRIORITIES
            )

    missing = {"title", "status", "priority"} - set(out)
    if missing:
        raise PersonalWorkspaceError(f"{sorted(missing)[0]} is required")
    out.setdefault("group", "General")
    out.setdefault("dueDate", "")
    out.setdefault("notes", "")
    return out
