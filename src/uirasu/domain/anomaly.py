"""Historical price anomaly detection, the second half of the hybrid resale radar (ADR 0004).

``detect_anomaly(offer, observations, rules, seller)`` compares an Offer's price with the **clean
historical median** of the same Product:

- the baseline is the observations of the Offer's Product Key, in the Offer's currency, observed
  **before** the Offer, and never a Possible Price Bug (``exclude_from_baseline``, ADR 0005), even
  if the caller passed one: one outlier must not poison a median;
- with fewer than ``min_samples`` such observations the detector **abstains** (no verdict);
- the drop is ``(median - price) / median`` as an exact percentage; at or above
  ``min_drop_percent`` the Offer is a **Price Anomaly**;
- a ``caution`` seller keeps the anomaly but suppresses its automatic alert, like a curated Resale
  Opportunity (ADR 0005).

All arithmetic is exact (``Decimal`` medians, ``Fraction`` comparisons). Pure and zero-I/O;
standard library only (ADR 0013).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from typing import Protocol

from uirasu.domain.money import Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey
from uirasu.domain.seller import SellerReliability

__all__ = [
    "AnomalyRules",
    "Observation",
    "PriceAnomaly",
    "clean_baseline",
    "detect_anomaly",
    "drop_percent",
    "median",
]

_HUNDRED = Decimal(100)


class Observation(Protocol):
    """What the detector reads from a price observation; the port's ``PriceObservation`` fits."""

    @property
    def product_key(self) -> ProductKey: ...

    @property
    def price(self) -> Money: ...

    @property
    def observed_at(self) -> datetime: ...

    @property
    def exclude_from_baseline(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class AnomalyRules:
    """How steep a drop below the clean median must be, and how much history it needs."""

    min_drop_percent: Decimal
    min_samples: int

    def __post_init__(self) -> None:
        if not isinstance(self.min_drop_percent, Decimal) or not self.min_drop_percent.is_finite():
            raise ValueError("min_drop_percent must be a finite Decimal.")
        if not Decimal(0) < self.min_drop_percent < _HUNDRED:
            raise ValueError("min_drop_percent must be between 0 and 100 (exclusive).")
        if (
            isinstance(self.min_samples, bool)
            or not isinstance(self.min_samples, int)
            or self.min_samples < 1
        ):
            raise ValueError("min_samples must be a positive int.")


@dataclass(frozen=True, slots=True)
class PriceAnomaly:
    """An Offer priced steeply below its Product's clean historical median."""

    offer: Offer
    median: Money
    drop_percent: Decimal
    samples: int
    seller: SellerReliability

    @property
    def automatic_alert(self) -> bool:
        """``False`` when the seller is ``caution``: report it, but do not alert automatically."""
        return self.seller.allows_automatic_resale_alert


def median(amounts: list[Decimal]) -> Decimal:
    """The exact median of a non-empty list of amounts."""
    ordered = sorted(amounts)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    with localcontext(Context(prec=100)):  # exact for any realistic amount
        return (ordered[middle - 1] + ordered[middle]) / 2


def drop_percent(median: Decimal, price: Decimal) -> Decimal:
    """How far ``price`` is below ``median``, in percent of the median (exact for any realistic
    amount); a Phase 2 edit rebuilds the shown drop from a stored median with it."""
    with localcontext(Context(prec=100)):
        return (median - price) * _HUNDRED / median


def clean_baseline(offer: Offer, observations: Iterable[Observation]) -> list[Decimal]:
    """The amounts of ``offer``'s Product in its currency, seen before it, never a price bug."""
    currency = offer.price.currency
    return [
        o.price.amount
        for o in observations
        if o.product_key == offer.product_key
        and o.price.currency == currency
        and not o.exclude_from_baseline
        and o.observed_at < offer.observed_at
    ]


def detect_anomaly(
    offer: Offer,
    observations: Iterable[Observation],
    rules: AnomalyRules,
    seller: SellerReliability,
) -> PriceAnomaly | None:
    """The Price Anomaly of ``offer``, or ``None`` (not steep enough, or too little history)."""
    if not isinstance(offer, Offer):
        raise TypeError(f"expected Offer, got {type(offer).__name__}.")
    if not isinstance(rules, AnomalyRules):
        raise TypeError(f"expected AnomalyRules, got {type(rules).__name__}.")
    if not isinstance(seller, SellerReliability):
        raise TypeError(f"expected SellerReliability, got {type(seller).__name__}.")
    currency = offer.price.currency
    baseline = clean_baseline(offer, observations)
    if len(baseline) < rules.min_samples:
        return None  # abstain: too little clean history
    middle = median(baseline)
    if middle <= 0:
        return None
    drop = (Fraction(middle) - Fraction(offer.price.amount)) / Fraction(middle) * 100
    if drop < Fraction(rules.min_drop_percent):
        return None
    return PriceAnomaly(
        offer=offer,
        median=Money(middle, currency),
        drop_percent=drop_percent(middle, offer.price.amount),
        samples=len(baseline),
        seller=seller,
    )
