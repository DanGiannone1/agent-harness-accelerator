"""Session store — IDA Navigation Agent.

Deliberately dumb: this dict holds identity and bookkeeping only (session_id,
thread_id, created_at, turn_count). It never reads or writes conversation
content — the deepagents checkpointer (InMemorySaver, keyed by thread_id) is
the actual source of conversation truth. Losing this dict loses the
*mapping*, not the conversation. See README.md §3 for the full explanation.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class Session:
    session_id: str
    thread_id:  str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    turn_count: int = 0


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def create(self) -> Session:
        session_id = str(uuid.uuid4())
        thread_id = str(uuid.uuid4())
        session = Session(session_id=session_id, thread_id=thread_id)
        self._sessions[session_id] = session
        return session

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    def delete(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None

    def increment_turn(self, session_id: str) -> None:
        session = self._sessions.get(session_id)
        if session:
            session.turn_count += 1
