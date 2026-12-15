"""The Coupon repository port: Coupons by store and code, and where each was published (ADR 0071).

A Coupon is stored once per sighting that the engine admits (``save``): the first post that
brought it (``source``, ``post_id``) and when (``first_seen``). It is **live** until it ends
(``end``) or expires: at its written validity, or ``COUPON_DEFAULT_VALIDITY`` after it was first
seen when the post wrote none. "Once per validity" is ``find_live``; the clock task reads
``expired``; an end signal from the source post reads ``by_post``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol, runtime_checkable

from uirasu.domain.coupon import Coupon
from uirasu.ports.offer_repository import Publication
from uirasu.ports.price_history import aware_utc
from uirasu.ports.source import check_ids

__all__ = [
    "COUPON_DEFAULT_VALIDITY",
    "CouponRepository",
    "StoredCoupon",
    "UnknownCouponError",
]

COUPON_DEFAULT_VALIDITY = timedelta(hours=24)


class UnknownCouponError(LookupError):
    """``add_publication`` or ``end`` named a Coupon that was never saved."""


@dataclass(frozen=True, slots=True)
class StoredCoupon:
    """A saved Coupon, the post that brought it first, and its publications, oldest first."""

    id: int
    coupon: Coupon
    source: str
    post_id: str
    first_seen: datetime
    ended_at: datetime | None = None
    publications: tuple[Publication, ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.id, bool) or not isinstance(self.id, int) or self.id < 1:
            raise ValueError("id must be a positive int.")
        if not isinstance(self.coupon, Coupon):
            raise TypeError(f"coupon must be a Coupon, got {type(self.coupon).__name__}.")
        check_ids(self.source, self.post_id)
        object.__setattr__(self, "first_seen", aware_utc(self.first_seen, "first_seen"))
        if self.ended_at is not None:
            object.__setattr__(self, "ended_at", aware_utc(self.ended_at, "ended_at"))

    @property
    def expires_at(self) -> datetime:
        """The written validity, or a day after the Coupon was first seen."""
        if self.coupon.valid_until is not None:
            return aware_utc(self.coupon.valid_until, "valid_until")
        return self.first_seen + COUPON_DEFAULT_VALIDITY

    def is_live(self, now: datetime) -> bool:
        return self.ended_at is None and now < self.expires_at


@runtime_checkable
class CouponRepository(Protocol):
    """Stores Coupons and records where each was published."""

    def save(
        self, coupon: Coupon, *, source: str, post_id: str, seen_at: datetime
    ) -> StoredCoupon: ...

    def find_live(self, store: str, code: str, now: datetime) -> StoredCoupon | None:
        """The newest saved Coupon of this store and code that is still live at ``now``."""
        ...

    def add_publication(self, coupon_id: int, publication: Publication) -> None: ...

    def by_post(self, source: str, post_id: str) -> tuple[StoredCoupon, ...]:
        """The Coupons that this post brought first, in the order they were saved."""
        ...

    def expired(self, now: datetime) -> tuple[StoredCoupon, ...]:
        """The Coupons not ended whose expiry is at or before ``now``."""
        ...

    def end(self, coupon_id: int, at: datetime) -> None:
        """Mark the Coupon ended; ending it again keeps the first time."""
        ...
