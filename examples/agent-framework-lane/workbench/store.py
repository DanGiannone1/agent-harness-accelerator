"""Self-contained seeded Engagement store for the standalone agent.

The CSA Workbench product keeps durable Engagement state in Cosmos DB. This lane
is deliberately dependency-free: a single SQLite file holds the same record shape
so the agent can be run, demoed, and evaluated without any Azure data plane.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_SLUG_RE = re.compile(r"[^a-z0-9]+")

SEED_USERS: tuple[dict[str, str], ...] = (
    {"id": "dan", "displayName": "Dan Giannone", "email": "dan@contoso.com"},
    {"id": "ava", "displayName": "Ava Restrepo", "email": "ava@contoso.com"},
    {"id": "sam", "displayName": "Sam Whitfield", "email": "sam@contoso.com"},
)

# Mirrors the product demo fixture in session-container/appdb.py (_seed_engagements)
# so this lane runs the canonical tests/evals suite unchanged. Membership shapes are
# the point: dan owns Acme and co-edits Initech, ava owns Initech and co-edits Acme,
# and sam solely owns Globex — which is what makes ACME-4-boundary assertable.
SEED_ENGAGEMENTS: tuple[dict[str, Any], ...] = (
    {
        "id": "eng-acme-ai-chatbot",
        "name": "Acme Internal AI Chatbot",
        "description": (
            "Employee-facing internal assistant on Azure OpenAI, grounded with RAG "
            "over Acme's HR and IT policy documents."
        ),
        "customer": "Acme Corp",
        "status": "green",
        "statusNote": "",
        "startDate": "2026-06-01",
        "targetDate": "2026-09-30",
        "createdBy": "dan",
        "members": [{"userId": "dan", "role": "owner"}, {"userId": "ava", "role": "editor"}],
        "tasks": [
            {"id": "tsk-acme-1", "title": "Finalize RAG grounding source list",
             "status": "open", "priority": "high", "dueDate": "2026-07-31", "assignee": "dan"},
            {"id": "tsk-acme-2", "title": "Draft pilot rollout comms",
             "status": "open", "priority": "medium", "dueDate": "2026-08-15", "assignee": "dan"},
        ],
        "milestones": [
            {"name": "Architecture sign-off", "date": "2026-06-20", "status": "done"},
            {"name": "Pilot to 500 employees", "date": "2026-09-30", "status": "in progress"},
        ],
        "risks": [
            {"summary": "Data-privacy review pending", "owner": "dan"},
        ],
        "artifacts": [],
    },
    {
        "id": "eng-globex-support-copilot",
        "name": "Globex Support Copilot",
        "description": "Customer-support copilot pilot for Globex's tier-1 help desk.",
        "customer": "Globex",
        "status": "green",
        "statusNote": "",
        "startDate": "2026-07-01",
        "targetDate": "2026-10-15",
        "createdBy": "sam",
        "members": [{"userId": "sam", "role": "owner"}],
        "tasks": [],
        "milestones": [
            {"name": "Intent taxonomy approved", "date": "2026-07-25", "status": "planned"},
        ],
        "risks": [],
        "artifacts": [],
    },
    {
        "id": "eng-initech-doc-search",
        "name": "Initech Document Search",
        "description": (
            "Enterprise document search over Initech's internal knowledge base "
            "using Azure AI Search."
        ),
        "customer": "Initech",
        "status": "yellow",
        "statusNote": "Waiting on Initech to provide the sample document corpus.",
        "startDate": "2026-07-10",
        "targetDate": "2026-11-30",
        "createdBy": "ava",
        "members": [{"userId": "ava", "role": "owner"}, {"userId": "dan", "role": "editor"}],
        "tasks": [
            {"id": "tsk-initech-1", "title": "Review Initech sample corpus once received",
             "status": "blocked", "priority": "medium", "dueDate": "", "assignee": "ava"},
        ],
        "milestones": [],
        "risks": [
            {"summary": "No corpus means the index design cannot be validated", "owner": "ava"},
        ],
        "artifacts": [],
    },
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _slug(name: str) -> str:
    return _SLUG_RE.sub("-", name.strip().lower()).strip("-")[:96] or "engagement"


class WorkbenchStore:
    """SQLite-backed Engagement repository and user directory."""

    def __init__(self, database_path: str = ":memory:"):
        self._lock = threading.RLock()
        if database_path != ":memory:":
            Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(database_path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._create_schema()
        self._seed_if_empty()

    def _create_schema(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    document TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS engagements (
                    id TEXT PRIMARY KEY,
                    document TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS personal (
                    actor_id TEXT PRIMARY KEY,
                    document TEXT NOT NULL
                );
                """
            )

    def _seed_if_empty(self) -> None:
        with self._lock, self._connection:
            seeded = self._connection.execute("SELECT COUNT(*) FROM engagements").fetchone()[0]
            if seeded:
                return
            for user in SEED_USERS:
                self._connection.execute(
                    "INSERT OR REPLACE INTO users (id, document) VALUES (?, ?)",
                    (user["id"], json.dumps(user)),
                )
            for engagement in SEED_ENGAGEMENTS:
                record = dict(engagement)
                record.setdefault("activity", [])
                record["createdAt"] = record.get("createdAt", _now())
                record["updatedAt"] = record["createdAt"]
                self._connection.execute(
                    "INSERT INTO engagements (id, document) VALUES (?, ?)",
                    (record["id"], json.dumps(record)),
                )

    # --- user directory -------------------------------------------------

    def lookup_user(self, reference: str) -> dict[str, Any] | None:
        """Resolve a user by ID, email, or display name."""
        reference = (reference or "").strip().lower()
        if not reference:
            return None
        with self._lock:
            rows = self._connection.execute("SELECT document FROM users").fetchall()
        for row in rows:
            user = json.loads(row["document"])
            candidates = {
                user["id"].lower(),
                (user.get("email") or "").lower(),
                (user.get("displayName") or "").lower(),
            }
            if reference in candidates - {""}:
                return user
        return None

    # --- personal workspace ---------------------------------------------

    def personal_tasks(self, actor_id: str) -> list[dict[str, Any]]:
        """The signed-in user's private task list."""
        with self._lock:
            row = self._connection.execute(
                "SELECT document FROM personal WHERE actor_id = ?", (actor_id,)
            ).fetchone()
        return json.loads(row["document"])["personalTasks"] if row else []

    def append_personal_task(self, actor_id: str, values: dict[str, Any]) -> dict[str, Any]:
        """Append a validated task, allocating the next `t-N` ID as the product does."""
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT document FROM personal WHERE actor_id = ?", (actor_id,)
            ).fetchone()
            state = json.loads(row["document"]) if row else {"personalTasks": []}
            tasks = state["personalTasks"]
            used = {t["id"] for t in tasks}
            index = 1
            while f"t-{index}" in used:
                index += 1
            task = {"id": f"t-{index}", **values, "subtasks": [], "createdAt": _now()}
            tasks.append(task)
            self._connection.execute(
                "INSERT OR REPLACE INTO personal (actor_id, document) VALUES (?, ?)",
                (actor_id, json.dumps(state)),
            )
        return task

    # --- engagement repository ------------------------------------------

    def create(self, actor_id: str, values: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connection:
            base = _slug(values["name"])
            engagement_id = f"eng-{base}"
            suffix = 2
            while self._connection.execute(
                "SELECT 1 FROM engagements WHERE id = ?", (engagement_id,)
            ).fetchone():
                engagement_id = f"eng-{base}-{suffix}"
                suffix += 1
            timestamp = _now()
            record: dict[str, Any] = {
                "id": engagement_id,
                "name": values["name"],
                "description": values.get("description", ""),
                "customer": values.get("customer", ""),
                "status": values.get("status", "green"),
                "statusNote": values.get("statusNote", ""),
                "startDate": values.get("startDate", ""),
                "targetDate": values.get("targetDate", ""),
                "createdBy": actor_id,
                "members": [{"userId": actor_id, "role": "owner"}],
                "tasks": [],
                "milestones": [],
                "risks": [],
                "artifacts": [],
                "activity": [],
                "createdAt": timestamp,
                "updatedAt": timestamp,
            }
            self._append_activity(record, actor_id, "engagement.created", record["name"])
            self._connection.execute(
                "INSERT INTO engagements (id, document) VALUES (?, ?)",
                (engagement_id, json.dumps(record)),
            )
            return record

    def load(self, engagement_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT document FROM engagements WHERE id = ?", (engagement_id,)
            ).fetchone()
        return json.loads(row["document"]) if row else None

    def list_for(self, actor_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT document FROM engagements ORDER BY id"
            ).fetchall()
        records = [json.loads(row["document"]) for row in rows]
        return [
            record for record in records
            if any(member.get("userId") == actor_id for member in record.get("members", []))
        ]

    def list_all(self) -> list[dict[str, Any]]:
        """Every Engagement regardless of membership; the eval state oracle needs this."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT document FROM engagements ORDER BY id"
            ).fetchall()
        return [json.loads(row["document"]) for row in rows]

    def update(self, engagement_id: str, mutator: Callable[[dict[str, Any]], Any]) -> Any:
        """Apply `mutator` under a lock and persist only when it asks to commit."""
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT document FROM engagements WHERE id = ?", (engagement_id,)
            ).fetchone()
            if row is None:
                return None
            record = json.loads(row["document"])
            mutation = mutator(record)
            if mutation.commit:
                record["updatedAt"] = _now()
                self._connection.execute(
                    "UPDATE engagements SET document = ? WHERE id = ?",
                    (json.dumps(record), engagement_id),
                )
            return mutation.outcome

    def log_activity(self, record: dict[str, Any], actor_id: str, action: str, detail: str) -> None:
        self._append_activity(record, actor_id, action, detail)

    @staticmethod
    def _append_activity(record: dict[str, Any], actor_id: str, action: str, detail: str) -> None:
        record.setdefault("activity", []).append(
            {"at": _now(), "actor": actor_id, "action": action, "detail": detail}
        )
