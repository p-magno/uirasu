"""OfferRepository port: Offers already seen and where they were published (ADR 0034).

Each post is stored once under ``(source, post_id)`` with its post time and normalized Offer, so a
replayed or re-polled post is never processed twice (``save`` returns ``False``). Each
publication of that Offer (Destination and ``publication_id``) is recorded with
``add_publication``, so a Phase 2 edit (ADR 0008, ADR 0036) or a later Great Deal (ADR 0030)
finds the messages to update and the Destinations already served.

After deduplication admits a post the engine calls ``mark_admitted``; a replay of an admitted post
finishes whatever a failure left out (its price, its missing publications), while a post never
admitted stays a duplicate. The engine checks ``destination_ids`` before publishing, so a
Destination is served once per post; ``add_publication`` returning ``False`` means another
publication was recorded for that Destination first (the new message is a duplicate). Publishing
and recording are two steps: a crash between them leaves a message the repository does not know, so
the engine records right after ``publish`` returns.

The port is synchronous, like the price history (ADR 0029): its adapter is the same local SQLite
file. All times are stored in UTC. The Offer of a post must come from the same Source.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from uirasu.domain.offer import Offer
from uirasu.ports.price_history import aware_utc
from uirasu.ports.source import check_ids

__all__ = ["OfferRepository", "Publication", "StoredOffer", "UnknownPostError"]


class UnknownPostError(LookupError):
    """A publication was recorded for a post that was never saved."""


@dataclass(frozen=True, slots=True)
class Publication:
    """One delivery of an Offer: the Destination and the Publisher's id for the message."""

    destination_id: str
    publication_id: str
    published_at: datetime

    def __post_init__(self) -> None:
        check_ids(
            self.destination_id,
            self.publication_id,
            owner_name="destination_id",
            item_name="publication_id",
        )
        object.__setattr__(self, "published_at", aware_utc(self.published_at, "published_at"))


@dataclass(frozen=True, slots=True)
class StoredOffer:
    """A saved post: its Offer and every publication so far, oldest first."""

    source: str
    post_id: str
    posted_at: datetime
    offer: Offer
    publications: tuple[Publication, ...] = ()
    admitted: bool = False

    @property
    def destination_ids(self) -> frozenset[str]:
        return frozenset(p.destination_id for p in self.publications)


@runtime_checkable
class OfferRepository(Protocol):
    """Stores Offers by post and records where each was published."""

    def save(self, source: str, post_id: str, posted_at: datetime, offer: Offer) -> bool:
        """Store a post's Offer; ``False`` when the post was already stored (nothing changes)."""
        ...

    def get(self, source: str, post_id: str) -> StoredOffer | None:
        """The stored post, or ``None``."""
        ...

    def mark_admitted(self, source: str, post_id: str) -> None:
        """Record that deduplication admitted the post, so a replay finishes it instead of
        skipping it (a post never admitted was a duplicate).

        Raises:
            UnknownPostError: if the post was never saved.
        """
        ...

    def add_publication(self, source: str, post_id: str, publication: Publication) -> bool:
        """Record a publication; ``False`` when that Destination already has one for the post.

        Raises:
            UnknownPostError: if the post was never saved.
        """
        ...
