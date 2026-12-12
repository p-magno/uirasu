"""Source port: a continuous stream of Source events (ADR 0033).

A **Source** (a Telegram channel, an RSS feed, a store API) exposes ``events()``, an asynchronous
iterator of events as they happen:

- ``SourcePost``: a new post carrying a raw Offer (``RawOffer``, normalized later by the engine);
- ``NewComments``: comments written under an earlier post, with that post's time, for the community
  signal of the general channel (ADR 0030).

A Source that can only be asked (feeds, store APIs) asks on its own schedule inside ``events()``.
Leaving the ``async for`` loop ends the stream; ``aclose()`` on the iterator releases what the
Source holds. Events are frozen dataclasses with their own validation, standard library only.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import RawOffer
from uirasu.ports.price_history import aware_utc

__all__ = ["NewComments", "Source", "SourceEvent", "SourcePost"]

_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_MAX_POST_ID = 200


def check_ids(source: object, post_id: object) -> None:
    """Validate a Source (or Destination) id and a post (or publication) id."""
    if not isinstance(source, str) or not _ID_RE.fullmatch(source):
        raise ValueError(f"source must be a lowercase identifier, got {source!r}.")
    if (
        not isinstance(post_id, str)
        or not post_id
        or len(post_id) > _MAX_POST_ID
        or not post_id.isprintable()
        or post_id != post_id.strip()
    ):
        raise ValueError(f"post_id must be printable text without outer spaces, got {post_id!r}.")


@dataclass(frozen=True, slots=True)
class SourcePost:
    """A new post that carries a raw Offer."""

    source: str
    post_id: str
    posted_at: datetime
    offer: RawOffer

    def __post_init__(self) -> None:
        check_ids(self.source, self.post_id)
        object.__setattr__(self, "posted_at", aware_utc(self.posted_at, "posted_at"))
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


SourceEvent = SourcePost | NewComments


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
