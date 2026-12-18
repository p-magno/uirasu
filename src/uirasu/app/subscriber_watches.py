"""Owner-scoped watch operations and fail-safe matching (ADR 0076, issue #202).

``SubscriberWatches`` is the one application workflow that every client (typed commands, guided
buttons, a visual client) calls: create, list, show, edit, pause, resume and delete, always for the
``owner`` the caller authenticated. How a transport identity becomes an ``owner`` is decided by
the client layer, not here.

``SubscriberWatchMatcher`` finds the active Subscriber Watches an Offer matches. A store problem
(a long lock, a broken file) must never stop editorial publication, so it logs the error and keeps
matching with the last watches it read; it never raises a store error to its caller. Delivering a
match to its owner belongs to the delivery queues (#210).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from uirasu.domain.money import Market
from uirasu.domain.offer import Offer
from uirasu.domain.subscriber_watch import (
    SubscriberWatch,
    SubscriberWatchMatch,
    WatchDraft,
    find_subscriber_watch_matches,
)
from uirasu.ports.subscriber_watches import SubscriberWatchRepository, WatchStoreError

__all__ = ["SubscriberWatchMatcher", "SubscriberWatches"]

_log = logging.getLogger("uirasu.watches")


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class SubscriberWatches:
    """The subscriber-facing watch operations, each scoped to the authenticated ``owner``."""

    repository: SubscriberWatchRepository
    market: Market
    clock: Callable[[], datetime] = field(default=_utc_now)

    def draft(self, fields: Mapping[str, object]) -> WatchDraft:
        """Validate subscriber-supplied fields; a field that picks a recipient is refused."""
        return WatchDraft.from_fields(fields, self.market)

    def create(
        self, owner: str, fields: Mapping[str, object], *, request_id: str
    ) -> SubscriberWatch:
        return self.repository.create(
            owner, self.draft(fields), request_id=request_id, now=self.clock()
        )

    def list(self, owner: str) -> tuple[SubscriberWatch, ...]:
        return self.repository.list(owner)

    def get(self, owner: str, watch_id: str) -> SubscriberWatch:
        return self.repository.get(owner, watch_id)

    def edit(
        self,
        owner: str,
        watch_id: str,
        fields: Mapping[str, object],
        *,
        expected_revision: int,
        request_id: str,
    ) -> SubscriberWatch:
        return self.repository.edit(
            owner,
            watch_id,
            self.draft(fields),
            expected_revision=expected_revision,
            request_id=request_id,
            now=self.clock(),
        )

    def pause(
        self, owner: str, watch_id: str, *, expected_revision: int | None = None
    ) -> SubscriberWatch:
        return self.repository.pause(
            owner, watch_id, now=self.clock(), expected_revision=expected_revision
        )

    def resume(
        self, owner: str, watch_id: str, *, expected_revision: int | None = None
    ) -> SubscriberWatch:
        return self.repository.resume(
            owner, watch_id, now=self.clock(), expected_revision=expected_revision
        )

    def delete(self, owner: str, watch_id: str, *, expected_revision: int | None = None) -> bool:
        return self.repository.delete(owner, watch_id, expected_revision=expected_revision)


@dataclass
class SubscriberWatchMatcher:
    """Matches Offers against the active Subscriber Watches without ever stopping the caller."""

    repository: SubscriberWatchRepository
    _snapshot: tuple[SubscriberWatch, ...] = field(default=(), init=False, repr=False)
    failures: int = field(default=0, init=False)

    def refresh(self) -> tuple[SubscriberWatch, ...]:
        """Read the active watches again; on a store error keep the last ones that were read."""
        try:
            self._snapshot = self.repository.active_watches()
        except WatchStoreError as error:
            self.failures += 1
            _log.warning(
                "subscriber watch store unavailable, using the last watches read",
                extra={"error_type": type(error).__name__, "watches": len(self._snapshot)},
            )
        return self._snapshot

    def matches(
        self, offer: Offer, *, niche: str | None = None
    ) -> tuple[SubscriberWatchMatch, ...]:
        """The active Subscriber Watches ``offer`` matches, read fresh from the store."""
        return find_subscriber_watch_matches(offer, self.refresh(), niche=niche)
