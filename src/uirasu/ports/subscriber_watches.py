"""The Subscriber Watch repository port: owner-scoped watch rules (ADR 0076, issue #202).

Every operation that reads or changes a watch takes the ``owner`` that the caller authenticated,
and only ever sees that owner's watches: another owner's watch is reported exactly like one that
does not exist (``UnknownWatchError``), so ids never leak across accounts.

- **Duplicate requests:** ``create``, ``edit`` and ``set_template`` take a client-chosen
  ``request_id``. Sending the same request again returns the watch it produced, not a second one;
  reusing a ``request_id`` for different content raises ``WatchRequestReusedError``.
- **Concurrent edits:** ``edit``, ``set_template``, ``pause``, ``resume`` and ``delete`` require
  ``expected_revision`` and refuse stale changes with
  ``WatchRevisionConflictError`` instead of overwriting a newer change. Pausing a paused watch or
  resuming an active one is a no-op, so a repeated tap changes nothing.
- **Locks:** when the store stays locked longer than its wait limit, the operation raises
  ``WatchStoreBusyError`` and changes nothing; the caller may retry.

``active_watches`` reads every owner's active watches for matching only; it is not reachable from
subscriber requests.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from uirasu.domain.subscriber_watch import SubscriberWatch, WatchDraft
from uirasu.domain.watch_template import WatchTemplate

__all__ = [
    "MAX_REQUEST_ID_LENGTH",
    "FamilyLimitError",
    "SubscriberWatchRepository",
    "UnknownWatchError",
    "WatchRequestReusedError",
    "WatchRevisionConflictError",
    "WatchStoreBusyError",
    "WatchStoreError",
    "check_request_id",
]

MAX_REQUEST_ID_LENGTH = 128


class WatchStoreError(RuntimeError):
    """Base class for the errors of a Subscriber Watch store."""


class UnknownWatchError(WatchStoreError, LookupError):
    """No watch with that id belongs to this owner (it may belong to nobody, or to someone else)."""


class WatchRevisionConflictError(WatchStoreError):
    """The watch changed since the caller read it; read it again before changing it."""

    def __init__(self, watch_id: str, expected: int, current: int) -> None:
        super().__init__(
            f"watch {watch_id} is at revision {current}, the request expected {expected}."
        )
        self.watch_id = watch_id
        self.expected = expected
        self.current = current


class FamilyLimitError(WatchStoreError):
    """Creating another watch would exceed the owner's family allowance."""


class WatchRequestReusedError(WatchStoreError):
    """A ``request_id`` already used for a different operation or different content."""


class WatchStoreBusyError(WatchStoreError):
    """The store stayed locked longer than the wait limit; nothing was changed."""


def check_request_id(value: object) -> str:
    """A client-chosen idempotency key: printable ASCII without spaces, 1 to 128 characters."""
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= MAX_REQUEST_ID_LENGTH
        or not value.isascii()
        or not value.isprintable()
        or " " in value
    ):
        raise ValueError(
            f"request_id must be 1 to {MAX_REQUEST_ID_LENGTH} printable ASCII characters "
            "without spaces."
        )
    return value


@runtime_checkable
class SubscriberWatchRepository(Protocol):
    """Owner-scoped storage of Subscriber Watches."""

    def create(
        self,
        owner: str,
        draft: WatchDraft,
        *,
        request_id: str,
        now: datetime,
        family_limit: int | None = None,
    ) -> SubscriberWatch: ...

    def list(self, owner: str) -> tuple[SubscriberWatch, ...]: ...

    def get(self, owner: str, watch_id: str) -> SubscriberWatch: ...

    def edit(
        self,
        owner: str,
        watch_id: str,
        draft: WatchDraft,
        *,
        expected_revision: int,
        request_id: str,
        now: datetime,
    ) -> SubscriberWatch: ...

    def set_template(
        self,
        owner: str,
        watch_id: str,
        template: WatchTemplate | None,
        *,
        expected_revision: int,
        request_id: str,
        now: datetime,
    ) -> SubscriberWatch: ...

    def pause(
        self, owner: str, watch_id: str, *, now: datetime, expected_revision: int
    ) -> SubscriberWatch: ...

    def resume(
        self, owner: str, watch_id: str, *, now: datetime, expected_revision: int
    ) -> SubscriberWatch: ...

    def delete(self, owner: str, watch_id: str, *, expected_revision: int) -> bool:
        """``True`` when this call deleted it; ``False`` when this owner has no such watch."""
        ...

    def active_watches(self) -> tuple[SubscriberWatch, ...]: ...
