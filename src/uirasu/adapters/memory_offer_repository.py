"""In-memory OfferRepository for the offline demo and tests (ADR 0034)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime, timedelta

from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import Offer
from uirasu.domain.seller import SellerInfo
from uirasu.ports.offer_repository import (
    Publication,
    StoredOffer,
    UnknownPostError,
    check_comments,
    check_seller,
)
from uirasu.ports.price_history import aware_utc
from uirasu.ports.source import check_ids

__all__ = ["InMemoryOfferRepository"]


class InMemoryOfferRepository:
    """OfferRepository kept in a dict; nothing survives the process."""

    def __init__(self) -> None:
        self._posts: dict[tuple[str, str], StoredOffer] = {}

    def save(
        self,
        source: str,
        post_id: str,
        posted_at: datetime,
        offer: Offer,
        seller: SellerInfo | None = None,
    ) -> bool:
        check_ids(source, post_id)
        moment = aware_utc(posted_at, "posted_at")
        if not isinstance(offer, Offer):
            raise ValueError(f"offer must be an Offer, got {type(offer).__name__}.")
        if offer.source != source:
            raise ValueError(f"offer.source {offer.source!r} does not match {source!r}.")
        check_seller(seller)
        key = (source, post_id)
        if key in self._posts:
            return False
        self._posts[key] = StoredOffer(source, post_id, moment, offer, seller=seller)
        return True

    def get(self, source: str, post_id: str) -> StoredOffer | None:
        check_ids(source, post_id)
        return self._posts.get((source, post_id))

    def personal_only_twins(self, offer: Offer, window: timedelta) -> tuple[StoredOffer, ...]:
        return tuple(
            post
            for post in self._posts.values()
            if post.admitted
            and post.offer.personal_only
            and post.offer.dedup_key == offer.dedup_key
            and abs(post.offer.observed_at - offer.observed_at) < window
            and post.posted_at > offer.observed_at - window
        )

    def taken_over_by(
        self, source: str, post_id: str, publication: Publication
    ) -> tuple[str, str] | None:
        return next(
            (
                key
                for key, post in self._posts.items()
                if key != (source, post_id)
                and not post.offer.personal_only
                and publication in post.publications
            ),
            None,
        )

    def mark_admitted(self, source: str, post_id: str) -> None:
        check_ids(source, post_id)
        stored = self._posts.get((source, post_id))
        if stored is None:
            raise UnknownPostError(f"post {post_id!r} of {source!r} was never saved.")
        self._posts[(source, post_id)] = replace(stored, admitted=True)

    def add_publication(self, source: str, post_id: str, publication: Publication) -> bool:
        check_ids(source, post_id)
        if not isinstance(publication, Publication):
            raise ValueError(f"expected Publication, got {type(publication).__name__}.")
        stored = self._posts.get((source, post_id))
        if stored is None:
            raise UnknownPostError(f"post {post_id!r} of {source!r} was never saved.")
        if publication.destination_id in stored.destination_ids:
            return False
        self._posts[(source, post_id)] = replace(
            stored, publications=(*stored.publications, publication)
        )
        return True

    def add_comments(self, source: str, post_id: str, comments: Iterable[SourceComment]) -> None:
        check_ids(source, post_id)
        new = check_comments(comments)
        stored = self._posts.get((source, post_id))
        if stored is None:
            raise UnknownPostError(f"post {post_id!r} of {source!r} was never saved.")
        self._posts[(source, post_id)] = replace(stored, comments=(*stored.comments, *new))
