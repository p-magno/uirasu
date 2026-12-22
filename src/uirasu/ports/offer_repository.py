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

What the engine needs about a post after it was handled is stored here too, so it survives a
restart (ADR 0038): the seller data of the post (``save(..., seller=...)``), the comments received
under it (``add_comments``), and the alert each publication carried (``Publication.alert``), so a
Phase 2 edit renders the same alert again.

The port is synchronous, like the price history (ADR 0029): its adapter is the same local SQLite
file. All times are stored in UTC. The Offer of a post must come from the same Source.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol, runtime_checkable

from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import Money
from uirasu.domain.offer import Offer
from uirasu.domain.routing import AlertKind
from uirasu.domain.seller import SellerInfo
from uirasu.ports.price_history import aware_utc
from uirasu.ports.source import check_ids

__all__ = [
    "OfferRepository",
    "Publication",
    "PublishedAlert",
    "StoredOffer",
    "UnknownPostError",
    "check_comments",
    "check_seller",
]


class UnknownPostError(LookupError):
    """A publication was recorded for a post that was never saved."""


def check_seller(seller: object) -> None:
    """``seller`` must be ``SellerInfo`` or ``None``."""
    if seller is not None and not isinstance(seller, SellerInfo):
        raise ValueError(f"seller must be SellerInfo or None, got {type(seller).__name__}.")


def check_comments(comments: object) -> tuple[SourceComment, ...]:
    """``comments`` as a tuple; it must be a collection of ``SourceComment`` values."""
    if isinstance(comments, SourceComment | str | bytes) or not isinstance(comments, Iterable):
        raise ValueError("comments must be a collection of SourceComment values.")
    found = tuple(comments)
    if not all(isinstance(c, SourceComment) for c in found):
        raise ValueError("comments must hold only SourceComment values.")
    return found


@dataclass(frozen=True, slots=True)
class PublishedAlert:
    """The alert a publication carried, so a Phase 2 edit renders it again after a restart.

    A Resale Opportunity names exactly one of what it found: the ``curated_item_id`` of a curated
    item (ADR 0004), or the ``anomaly_median`` and ``anomaly_samples`` of a Price Anomaly. A
    Watch Match names ``watch_rule_id`` (ADR 0068). Every other kind carries none of them.
    """

    kind: AlertKind
    curated_item_id: str | None = None
    anomaly_median: Money | None = None
    anomaly_samples: int | None = None
    watch_rule_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, AlertKind):
            raise ValueError(f"kind must be an AlertKind, got {self.kind!r}.")
        curated = self.curated_item_id is not None
        anomaly = self.anomaly_median is not None or self.anomaly_samples is not None
        watch = self.watch_rule_id is not None
        if self.kind is AlertKind.WATCH_MATCH:
            if curated or anomaly or not watch:
                raise ValueError(
                    "a Watch Match alert names watch_rule_id and no curated item or Price Anomaly."
                )
            if not isinstance(self.watch_rule_id, str) or not self.watch_rule_id.strip():
                raise ValueError(
                    f"watch_rule_id must be a non-empty string, got {self.watch_rule_id!r}."
                )
            return
        if watch:
            raise ValueError("only a Watch Match alert names a watch_rule_id.")
        if self.kind is not AlertKind.RESALE_OPPORTUNITY:
            if curated or anomaly:
                raise ValueError(
                    "only a Resale Opportunity alert names a curated item or a Price Anomaly."
                )
            return
        if curated == anomaly:
            raise ValueError(
                "a Resale Opportunity alert names exactly one curated item or one Price Anomaly."
            )
        if curated:
            # The same rule as CuratedItem.id, so any curated item can be recorded.
            if not isinstance(self.curated_item_id, str) or not self.curated_item_id.strip():
                raise ValueError(
                    f"curated_item_id must be a non-empty string, got {self.curated_item_id!r}."
                )
            return
        if not isinstance(self.anomaly_median, Money) or not self.anomaly_median.is_positive:
            raise ValueError("anomaly_median must be a positive Money.")
        samples = self.anomaly_samples
        if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
            raise ValueError("anomaly_samples must be a positive int.")


@dataclass(frozen=True, slots=True)
class Publication:
    """One delivery of an Offer: the Destination, the Publisher's id, and the alert it carried.

    ``alert`` is ``None`` for publications recorded without it (before ADR 0038).
    """

    destination_id: str
    publication_id: str
    published_at: datetime
    alert: PublishedAlert | None = None

    def __post_init__(self) -> None:
        check_ids(
            self.destination_id,
            self.publication_id,
            owner_name="destination_id",
            item_name="publication_id",
        )
        object.__setattr__(self, "published_at", aware_utc(self.published_at, "published_at"))
        if self.alert is not None and not isinstance(self.alert, PublishedAlert):
            raise ValueError(f"alert must be PublishedAlert or None, got {self.alert!r}.")


@dataclass(frozen=True, slots=True)
class StoredOffer:
    """A saved post: its Offer, seller, comments, and every publication so far, oldest first."""

    source: str
    post_id: str
    posted_at: datetime
    offer: Offer
    publications: tuple[Publication, ...] = ()
    admitted: bool = False
    seller: SellerInfo | None = None
    comments: tuple[SourceComment, ...] = ()

    @property
    def destination_ids(self) -> frozenset[str]:
        return frozenset(p.destination_id for p in self.publications)


@runtime_checkable
class OfferRepository(Protocol):
    """Stores Offers by post and records where each was published."""

    def save(
        self,
        source: str,
        post_id: str,
        posted_at: datetime,
        offer: Offer,
        seller: SellerInfo | None = None,
    ) -> bool:
        """Store a post's Offer and seller data; ``False`` when the post was already stored
        (nothing changes)."""
        ...

    def get(self, source: str, post_id: str) -> StoredOffer | None:
        """The stored post, or ``None``."""
        ...

    def personal_only_twins(self, offer: Offer, window: timedelta) -> tuple[StoredOffer, ...]:
        """The admitted posts marked personal only (ADR 0111) of the same Product at the same
        price, observed less than ``window`` before or after ``offer`` and posted after that
        window began."""
        ...

    def taken_over_by(
        self, source: str, post_id: str, publication: Publication
    ) -> tuple[str, str] | None:
        """The public post (source, post id) that recorded this very publication of a personal-only
        post as its own (ADR 0111), or ``None``."""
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

    def add_comments(self, source: str, post_id: str, comments: Iterable[SourceComment]) -> None:
        """Add comments received under the post, after those already stored, in order.

        Every comment is kept, even one with the same time and text as another (two people can
        write "comprei" in the same minute).

        Raises:
            UnknownPostError: if the post was never saved.
        """
        ...
