"""The pilot's subscriber registry (ADR 0086, issue #207).

A Subscriber is a person who joined the free pilot from a private chat with the bot. The registry
records their Telegram user id, when they joined, and whether they stopped (``/parar``) or blocked
the bot. Its ``owner`` is the opaque owner id of their Subscriber Watches, so stopping or blocking
interrupts delivery without deleting a single watch.

Rows are personal data: the Telegram id never appears in ``repr`` (logs, tracebacks) and never
leaves the watch store for editorial state.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from uirasu.domain.routing import Destination
from uirasu.domain.subscriber_watch import check_owner

__all__ = ["Subscriber", "SubscriberAddressBook", "SubscriberRegistry", "check_telegram_id"]


def check_telegram_id(value: object) -> int:
    """A Telegram user id of a person: a positive int (groups and channels are negative)."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("telegram_id must be a positive int.")
    return value


@dataclass(frozen=True, slots=True)
class Subscriber:
    """One person in the pilot; ``active`` when they neither stopped nor blocked the bot."""

    owner: str
    telegram_id: int
    joined_at: datetime
    stopped_at: datetime | None = None
    blocked_at: datetime | None = None
    unblocked_at: datetime | None = None

    def __post_init__(self) -> None:
        check_owner(self.owner)
        check_telegram_id(self.telegram_id)
        for name in ("joined_at", "stopped_at", "blocked_at", "unblocked_at"):
            value = getattr(self, name)
            if value is None and name != "joined_at":
                continue
            if not isinstance(value, datetime) or value.tzinfo is None:
                raise ValueError(f"{name} must be a timezone-aware datetime.")

    @property
    def active(self) -> bool:
        return self.stopped_at is None and self.blocked_at is None

    def __repr__(self) -> str:  # the Telegram id and the owner stay out of logs
        return (
            f"Subscriber(owner=<redacted>, telegram_id=<redacted>, active={self.active}, "
            f"stopped={self.stopped_at is not None}, blocked={self.blocked_at is not None})"
        )


@runtime_checkable
class SubscriberRegistry(Protocol):
    """Who is in the pilot. Every change is idempotent, so a replayed update changes nothing."""

    def find(self, telegram_id: int) -> Subscriber | None:
        """The subscriber of this Telegram user, in any state, or ``None``."""
        ...

    def get(self, owner: str) -> Subscriber | None:
        """The subscriber that owns these watches, or ``None``."""
        ...

    def join(self, telegram_id: int, *, now: datetime) -> Subscriber:
        """Register a newcomer, or make an existing subscriber active again (stop and block
        cleared, ``joined_at`` kept)."""
        ...

    def stop(self, owner: str, *, now: datetime) -> Subscriber:
        """``/parar``: no more alerts; the watches stay. Stopping twice keeps the first time."""
        ...

    def mark_blocked(self, owner: str, *, now: datetime) -> Subscriber:
        """The person blocked the bot at ``now``. Marking twice keeps the first time, and a
        block older than the last ``unblock`` or ``join`` (a late report) changes nothing."""
        ...

    def unblock(self, owner: str, *, now: datetime) -> Subscriber:
        """The person wrote again at ``now``, so they no longer block the bot. A stop is kept."""
        ...


class SubscriberAddressBook(Protocol):
    """Where an owner's alerts go right now: their private Destination, or ``None`` when they are
    not an active subscriber."""

    def destination(self, owner: str) -> Destination | None: ...

    def blocked(self, owner: str, *, at: datetime) -> None:
        """A send started at ``at`` failed because the owner blocked the bot."""
        ...
