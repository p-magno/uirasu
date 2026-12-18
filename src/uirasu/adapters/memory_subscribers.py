"""An in-memory ``SubscriberRegistry`` for tests and offline runs (ADR 0086)."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime

from uirasu.domain.subscriber_watch import check_owner
from uirasu.ports.subscribers import Subscriber, check_telegram_id

__all__ = ["InMemorySubscriberRegistry"]


def _owner() -> str:
    return "s-" + secrets.token_hex(8)


@dataclass
class InMemorySubscriberRegistry:
    """Subscribers in a dict; ``owner_factory`` names a newcomer's watches."""

    owner_factory: Callable[[], str] = field(default=_owner)
    _by_owner: dict[str, Subscriber] = field(default_factory=dict, init=False, repr=False)
    _owners: dict[int, str] = field(default_factory=dict, init=False, repr=False)

    def __len__(self) -> int:
        return len(self._by_owner)

    def find(self, telegram_id: int) -> Subscriber | None:
        owner = self._owners.get(check_telegram_id(telegram_id))
        return None if owner is None else self._by_owner[owner]

    def get(self, owner: str) -> Subscriber | None:
        return self._by_owner.get(check_owner(owner))

    def _known(self, owner: str) -> Subscriber:
        found = self.get(owner)
        if found is None:
            raise LookupError("unknown subscriber")
        return found

    def _put(self, subscriber: Subscriber) -> Subscriber:
        self._by_owner[subscriber.owner] = subscriber
        self._owners[subscriber.telegram_id] = subscriber.owner
        return subscriber

    def join(self, telegram_id: int, *, now: datetime) -> Subscriber:
        found = self.find(telegram_id)
        if found is not None:
            if found.active:
                return found  # a replayed /start changes nothing
            return self._put(replace(found, stopped_at=None, blocked_at=None, unblocked_at=now))
        owner = check_owner(self.owner_factory())
        if owner in self._by_owner:
            raise ValueError("owner_factory repeated an owner id.")
        return self._put(Subscriber(owner, telegram_id, now))

    def stop(self, owner: str, *, now: datetime) -> Subscriber:
        found = self._known(owner)
        return self._put(replace(found, stopped_at=found.stopped_at or now))

    def mark_blocked(self, owner: str, *, now: datetime) -> Subscriber:
        found = self._known(owner)
        if found.unblocked_at is not None and now < found.unblocked_at:
            return found  # a late report from before the person came back
        return self._put(replace(found, blocked_at=found.blocked_at or now))

    def unblock(self, owner: str, *, now: datetime) -> Subscriber:
        return self._put(replace(self._known(owner), blocked_at=None, unblocked_at=now))
