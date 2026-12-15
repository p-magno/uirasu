"""Source port: a continuous stream of Source events (ADR 0033).

A **Source** (a Telegram channel, an RSS feed, a store API) exposes ``events()``, an asynchronous
iterator of events as they happen:

- ``SourcePost``: a new post carrying a raw Offer (``RawOffer``, normalized later by the engine)
  and, when the Source knows it, the seller data for Seller Reliability (ADR 0005);
- ``NewComments``: comments written under an earlier post, with that post's time, for the community
  signal of the general channel (ADR 0030);
- ``PostText``: the text of a post that did not become an Offer, for the engine to read it itself
  (ADR 0071).

A Source that can only be asked (feeds, store APIs) asks on its own schedule inside ``events()``.
Leaving the ``async for`` loop ends the stream. A Source that holds resources (a connection, a
session) returns an async generator, or an iterator with ``aclose()``, which the engine calls when
it stops reading. Events are frozen dataclasses with their own validation, standard library only.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import RawOffer
from uirasu.domain.seller import SellerInfo
from uirasu.ports.price_history import aware_utc

__all__ = ["NewComments", "PostText", "Source", "SourceEvent", "SourcePost", "check_ids"]

_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_MAX_POST_ID = 200
_MAX_TEXT = 4096


def check_ids(
    owner: object, item: object, *, owner_name: str = "source", item_name: str = "post_id"
) -> None:
    """Validate an owner id (Source, Destination) and an item id (post, publication)."""
    if not isinstance(owner, str) or not _ID_RE.fullmatch(owner):
        raise ValueError(f"{owner_name} must be a lowercase identifier, got {owner!r}.")
    if (
        not isinstance(item, str)
        or not item
        or len(item) > _MAX_POST_ID
        or not item.isprintable()
        or item != item.strip()
    ):
        raise ValueError(f"{item_name} must be printable text without outer spaces, got {item!r}.")


@dataclass(frozen=True, slots=True)
class SourcePost:
    """A new post that carries a raw Offer."""

    source: str
    post_id: str
    posted_at: datetime
    offer: RawOffer
    seller: SellerInfo | None = None

    def __post_init__(self) -> None:
        check_ids(self.source, self.post_id)
        object.__setattr__(self, "posted_at", aware_utc(self.posted_at, "posted_at"))
        if self.seller is not None and not isinstance(self.seller, SellerInfo):
            raise ValueError(
                f"seller must be SellerInfo or None, got {type(self.seller).__name__}."
            )
        if not isinstance(self.offer, RawOffer):
            raise ValueError(f"offer must be a RawOffer, got {type(self.offer).__name__}.")
        if self.offer.source != self.source:
            raise ValueError(
                f"offer.source {self.offer.source!r} does not match the post's {self.source!r}."
            )


@dataclass(frozen=True, slots=True)
class NewComments:
    """Comments written under an earlier post, since the last event for that post."""

    source: str
    post_id: str
    posted_at: datetime
    comments: tuple[SourceComment, ...]

    def __post_init__(self) -> None:
        check_ids(self.source, self.post_id)
        object.__setattr__(self, "posted_at", aware_utc(self.posted_at, "posted_at"))
        if isinstance(self.comments, SourceComment | str):
            raise ValueError("comments must be a collection of SourceComment values.")
        comments = tuple(self.comments)
        if not comments or not all(isinstance(c, SourceComment) for c in comments):
            raise ValueError("comments must hold at least one SourceComment.")
        object.__setattr__(self, "comments", comments)


@dataclass(frozen=True, slots=True)
class PostText:
    """The text of a post that did not become an Offer (ADR 0071)."""

    source: str
    post_id: str
    posted_at: datetime
    text: str

    def __post_init__(self) -> None:
        check_ids(self.source, self.post_id)
        object.__setattr__(self, "posted_at", aware_utc(self.posted_at, "posted_at"))
        if not isinstance(self.text, str):
            raise ValueError(f"text must be a string, got {type(self.text).__name__}.")
        if not self.text.strip():
            raise ValueError("text must not be empty or blank.")
        if len(self.text) > _MAX_TEXT:
            raise ValueError(f"text must be at most {_MAX_TEXT} characters, got {len(self.text)}.")


SourceEvent = SourcePost | NewComments | PostText


@runtime_checkable
class Source(Protocol):
    """A permitted Source of Offers (ADR 0003): an id and a stream of events."""

    @property
    def id(self) -> str:
        """The Source id used in ``sources.toml`` and on every event."""
        ...

    def events(self) -> AsyncIterator[SourceEvent]:
        """New posts and new comments, as they happen."""
        ...
