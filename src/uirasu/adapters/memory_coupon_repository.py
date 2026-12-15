"""In-memory ``CouponRepository`` (ADR 0071), for the demo and the tests."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from uirasu.domain.coupon import Coupon
from uirasu.ports.coupon_repository import StoredCoupon, UnknownCouponError
from uirasu.ports.offer_repository import Publication
from uirasu.ports.price_history import aware_utc

__all__ = ["InMemoryCouponRepository"]


class InMemoryCouponRepository:
    def __init__(self) -> None:
        self._coupons: dict[int, StoredCoupon] = {}

    def save(self, coupon: Coupon, *, source: str, post_id: str, seen_at: datetime) -> StoredCoupon:
        stored = StoredCoupon(len(self._coupons) + 1, coupon, source, post_id, seen_at)
        self._coupons[stored.id] = stored
        return stored

    def find_live(self, store: str, code: str, now: datetime) -> StoredCoupon | None:
        now = aware_utc(now, "now")
        live = [
            c
            for c in self._coupons.values()
            if (c.coupon.store, c.coupon.code) == (store, code) and c.is_live(now)
        ]
        return live[-1] if live else None

    def _get(self, coupon_id: int) -> StoredCoupon:
        try:
            return self._coupons[coupon_id]
        except KeyError:
            raise UnknownCouponError(f"no Coupon {coupon_id}.") from None

    def add_publication(self, coupon_id: int, publication: Publication) -> None:
        if not isinstance(publication, Publication):
            raise TypeError(f"expected Publication, got {type(publication).__name__}.")
        stored = self._get(coupon_id)
        self._coupons[coupon_id] = replace(stored, publications=(*stored.publications, publication))

    def by_post(self, source: str, post_id: str) -> tuple[StoredCoupon, ...]:
        return tuple(
            c for c in self._coupons.values() if (c.source, c.post_id) == (source, post_id)
        )

    def expired(self, now: datetime) -> tuple[StoredCoupon, ...]:
        now = aware_utc(now, "now")
        return tuple(
            c for c in self._coupons.values() if c.ended_at is None and c.expires_at <= now
        )

    def end(self, coupon_id: int, at: datetime) -> None:
        stored = self._get(coupon_id)
        if stored.ended_at is None:
            self._coupons[coupon_id] = replace(stored, ended_at=aware_utc(at, "at"))
