"""In-memory chat sessions for the watch chat (``WatchChatSessions``, issue #207).

Sessions live only in this process: after a restart every unfinished draft is gone and old
[Save] buttons answer "expired", which is the safe outcome for a stale confirmation. Saved watches
are never here; they live in the watch store. The number of owners kept is bounded, and the
session that expires first is dropped when the bound is reached.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from uirasu.domain.subscriber_watch import check_owner
from uirasu.ports.watch_chat import ChatSession

__all__ = ["DEFAULT_MAX_OWNERS", "MemoryWatchChatSessions"]

DEFAULT_MAX_OWNERS = 10_000


@dataclass
class MemoryWatchChatSessions:
    """``WatchChatSessions`` in a dict; one instance per bot process."""

    max_owners: int = DEFAULT_MAX_OWNERS
    _sessions: dict[str, ChatSession] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.max_owners, bool) or not isinstance(self.max_owners, int):
            raise ValueError("max_owners must be a positive int.")
        if self.max_owners < 1:
            raise ValueError("max_owners must be a positive int.")

    def __len__(self) -> int:
        return len(self._sessions)

    def get(self, owner: str, *, now: datetime) -> ChatSession | None:
        check_owner(owner)
        session = self._sessions.get(owner)
        if session is None:
            return None
        if session.expires_at <= now:
            del self._sessions[owner]
            return None
        return session

    def put(self, owner: str, session: ChatSession) -> None:
        check_owner(owner)
        if not isinstance(session, ChatSession):
            raise TypeError(f"expected ChatSession, got {type(session).__name__}.")
        if owner not in self._sessions and len(self._sessions) >= self.max_owners:
            oldest = min(self._sessions, key=lambda key: self._sessions[key].expires_at)
            del self._sessions[oldest]
        self._sessions[owner] = session

    def drop(self, owner: str) -> None:
        check_owner(owner)
        self._sessions.pop(owner, None)
