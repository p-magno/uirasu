"""Comparable variant price evidence for subscriber watches (ADR 0081, ADR 0083, issue #211).

This module is the pure domain side of the watch evidence display:

- ``VariantIdentity`` keeps the attributes that make two listings comparable: family,
  market (country and currency), condition, size, edition, and color. ``None`` means an
  unknown value (for example a retailer id does not establish the color) and never equals
  a known value, so no color is inferred.
- ``summarize_variant`` shows the trailing 45-day median, lowest observed price, clean
  sample count, and actual coverage (distinct trailing days with usable observations), and
  distinguishes a partial window from a fully observed one. The display period is a
  parameter so a later dashboard selector can change it without changing the default.
- ``evaluate_price_drop`` applies ADR 0069 separately from the display period: a candidate
  observation drops at least 25% from the clean median of the same Product Key and currency
  over the preceding 90 days, with at least three clean earlier observations. It never
  changes editorial routing, subscriber ceilings, or publication rules.

Only usable observations enter either calculation: same comparable variant, matching
currency, not flagged ``exclude_from_baseline``, positive price, and not in the future
(for the display window). Consecutive unchanged prices per listing and source are counted
once. No data is deleted or
retained differently here: the module reads observations and returns evidence.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol

from uirasu.domain.anomaly import drop_percent, median
from uirasu.domain.great_deal import PriceDropRules
from uirasu.domain.money import Market, Money
from uirasu.domain.product_key import ProductKey

__all__ = [
    "DEFAULT_DISPLAY_DAYS",
    "DEFAULT_PRICE_DROP_RULES",
    "PriceDropEvidence",
    "PriceSummary",
    "VariantIdentity",
    "VariantObservation",
    "evaluate_price_drop",
    "summarize_variant",
    "summarize_variants",
]

DEFAULT_DISPLAY_DAYS = 45
DEFAULT_PRICE_DROP_RULES = PriceDropRules(
    min_drop_percent=Decimal("25"),
    min_samples=3,
    lookback_days=90,
)
_DAY = timedelta(days=1)


class Observation(Protocol):
    """The fields read from a price observation (the repository's ``PriceObservation`` fits)."""

    @property
    def product_key(self) -> ProductKey: ...

    @property
    def price(self) -> Money: ...

    @property
    def observed_at(self) -> datetime: ...

    @property
    def source(self) -> str: ...

    @property
    def exclude_from_baseline(self) -> bool: ...


def _fold_text(value: object, what: str, *, optional: bool) -> str | None:
    if value is None:
        if optional:
            return None
        raise ValueError(f"{what} must be a non-empty string.")
    if not isinstance(value, str):
        raise ValueError(f"{what} must be a string, got {type(value).__name__}.")
    decomposed = unicodedata.normalize("NFKD", value)
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    cleaned = " ".join(folded.split())
    if not cleaned:
        raise ValueError(f"{what} must be a non-empty string.")
    return cleaned


def _aware_utc(moment: object, what: str) -> datetime:
    if not isinstance(moment, datetime) or moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"{what} must be a timezone-aware datetime.")
    return moment.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class VariantIdentity:
    """The comparable identity of one product variant (ADR 0083).

    ``market`` preserves both the market and its currency; ``color=None`` means unknown and
    is distinct from every known color.
    """

    family: str
    market: Market
    condition: str
    size: str | None = None
    edition: str | None = None
    color: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.market, Market):
            raise ValueError("market must be a Market.")
        family = _fold_text(self.family, "family", optional=False)
        condition = _fold_text(self.condition, "condition", optional=False)
        object.__setattr__(self, "family", family)
        object.__setattr__(self, "condition", condition)
        object.__setattr__(self, "size", _fold_text(self.size, "size", optional=True))
        object.__setattr__(self, "edition", _fold_text(self.edition, "edition", optional=True))
        object.__setattr__(self, "color", _fold_text(self.color, "color", optional=True))

    @property
    def currency(self) -> str:
        """The currency of the variant's market."""
        return self.market.currency


@dataclass(frozen=True, slots=True)
class VariantObservation:
    """One observed price attributed to a comparable variant."""

    variant: VariantIdentity
    observation: Observation

    def __post_init__(self) -> None:
        if not isinstance(self.variant, VariantIdentity):
            raise ValueError("variant must be a VariantIdentity.")
        observation = self.observation
        if not isinstance(observation.product_key, ProductKey):
            raise ValueError("observation.product_key must be a ProductKey.")
        if not isinstance(observation.price, Money) or not observation.price.is_positive:
            raise ValueError("observation.price must be positive Money.")
        if not isinstance(observation.source, str) or not observation.source.strip():
            raise ValueError("observation.source must be a non-empty string.")
        if not isinstance(observation.exclude_from_baseline, bool):
            raise ValueError("observation.exclude_from_baseline must be a bool.")
        _aware_utc(observation.observed_at, "observation.observed_at")


@dataclass(frozen=True, slots=True)
class PriceSummary:
    """What a shopper sees for one comparable variant over a display window."""

    variant: VariantIdentity
    window_days: int
    window_start: datetime
    window_end: datetime
    sample_count: int
    median: Money | None
    minimum: Money | None
    covered_days: int

    @property
    def is_partial(self) -> bool:
        """Whether actual coverage has fewer days than the requested display window."""
        return self.covered_days < self.window_days

    @property
    def has_evidence(self) -> bool:
        """Whether at least one clean observation falls in the window."""
        return self.sample_count > 0


@dataclass(frozen=True, slots=True)
class PriceDropEvidence:
    """A candidate observation that qualifies as a price drop against earlier history."""

    candidate: VariantObservation
    median: Money
    drop_percent: Decimal
    samples: int
    lookback_days: int


def _check_days(days: object, what: str = "days") -> int:
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ValueError(f"{what} must be a positive int.")
    return days


def _changes(rows: Iterable[Observation]) -> Iterable[Observation]:
    """Keep the first sighting of each price run, including returns to an old price."""
    last: dict[tuple[ProductKey, str], Money] = {}
    for row in sorted(rows, key=lambda r: (r.observed_at.astimezone(UTC), r.price.amount)):
        key = row.product_key, row.source
        if last.get(key) != row.price:
            last[key] = row.price
            yield row


def _incomplete(variant: VariantIdentity) -> bool:
    return variant.condition == "unknown" or None in (variant.color, variant.size, variant.edition)


def _is_usable(variant: VariantIdentity, observation: Observation) -> bool:
    return not observation.exclude_from_baseline and observation.price.currency == variant.currency


def _check_variant_observation(item: object) -> VariantObservation:
    if not isinstance(item, VariantObservation):
        raise TypeError(f"expected VariantObservation, got {type(item).__name__}.")
    return item


def _coverage_slot(offset: timedelta, days: int) -> int:
    index = offset // _DAY
    return min(index, days - 1)


def summarize_variant(
    variant: VariantIdentity,
    observations: Iterable[VariantObservation],
    *,
    as_of: datetime,
    days: int = DEFAULT_DISPLAY_DAYS,
) -> PriceSummary:
    """The trailing ``days``-day price summary for one comparable variant.

    The window is the inclusive instant range ``[as_of - days, as_of]``. Only clean,
    positive observations in the variant's currency are used; consecutive unchanged prices per
    listing and source count once.
    ``covered_days`` is the number of distinct trailing 24-hour slots anchored at
    ``as_of`` with at least one usable observation, so a history covering only part of the
    window is marked ``is_partial``.

    Raises:
        ValueError: if ``variant``, ``as_of``, or ``days`` is invalid.
        TypeError: if an item of ``observations`` is not a ``VariantObservation``.
    """
    if not isinstance(variant, VariantIdentity):
        raise ValueError("variant must be a VariantIdentity.")
    end = _aware_utc(as_of, "as_of")
    window_days = _check_days(days)
    start = end - timedelta(days=window_days)
    rows: list[Observation] = []
    for item in observations:
        entry = _check_variant_observation(item)
        if entry.variant != variant:
            continue
        observation = entry.observation
        if not _is_usable(variant, observation):
            continue
        moment = _aware_utc(observation.observed_at, "observed_at")
        if moment < start or moment > end:
            continue
        rows.append(observation)
    # A missing attribute cannot establish equivalence across listings.
    if _incomplete(variant) and len({row.product_key for row in rows}) > 1:
        rows.clear()
    changes = list(_changes(rows))
    amounts = [row.price.amount for row in changes]
    slots = {_coverage_slot(end - row.observed_at.astimezone(UTC), window_days) for row in changes}
    if not amounts:
        return PriceSummary(
            variant=variant,
            window_days=window_days,
            window_start=start,
            window_end=end,
            sample_count=0,
            median=None,
            minimum=None,
            covered_days=0,
        )
    middle = median(amounts)
    currency = variant.currency
    return PriceSummary(
        variant=variant,
        window_days=window_days,
        window_start=start,
        window_end=end,
        sample_count=len(amounts),
        median=Money(middle, currency),
        minimum=Money(min(amounts), currency),
        covered_days=len(slots),
    )


def summarize_variants(
    observations: Iterable[VariantObservation],
    *,
    as_of: datetime,
    days: int = DEFAULT_DISPLAY_DAYS,
) -> tuple[PriceSummary, ...]:
    """Summarize every comparable variant present in ``observations`` separately."""
    grouped: dict[tuple[VariantIdentity, str], list[VariantObservation]] = {}
    for item in observations:
        entry = _check_variant_observation(item)
        listing = str(entry.observation.product_key) if _incomplete(entry.variant) else ""
        grouped.setdefault((entry.variant, listing), []).append(entry)
    return tuple(
        summarize_variant(key[0], grouped[key], as_of=as_of, days=days)
        for key in sorted(grouped, key=lambda k: (_variant_sort_key(k[0]), k[1]))
    )


def _variant_sort_key(variant: VariantIdentity) -> tuple[object, ...]:
    return (
        variant.family,
        variant.market.country,
        variant.market.currency,
        variant.market.locale,
        variant.condition,
        variant.size or "",
        variant.edition or "",
        variant.color or "",
    )


def evaluate_price_drop(
    candidate: VariantObservation,
    history: Iterable[VariantObservation],
    *,
    rules: PriceDropRules = DEFAULT_PRICE_DROP_RULES,
) -> PriceDropEvidence | None:
    """The ADR 0069 price-drop evidence for ``candidate``, or ``None``.

    The baseline uses the same Product Key, currency, and comparable variant, observations
    strictly earlier than the candidate and no older than ``rules.lookback_days`` (inclusive
    lower bound, matching the history query), clean (never a Possible Price Bug), with
    consecutive unchanged prices per listing and source counted once. Fewer than
    ``rules.min_samples`` earlier prices abstain. The drop
    is at least ``rules.min_drop_percent`` below the clean median. Changing the display
    period never changes this test.
    """
    if not isinstance(candidate, VariantObservation):
        raise TypeError(f"expected VariantObservation, got {type(candidate).__name__}.")
    if not isinstance(rules, PriceDropRules):
        raise TypeError(f"expected PriceDropRules, got {type(rules).__name__}.")
    target = candidate.observation
    variant = candidate.variant
    if not _is_usable(variant, target):
        return None
    end = _aware_utc(target.observed_at, "observed_at")
    start = end - rules.lookback
    rows: list[Observation] = []
    for item in history:
        entry = _check_variant_observation(item)
        if entry.variant != variant:
            continue
        observation = entry.observation
        if not _is_usable(variant, observation):
            continue
        if observation.product_key != target.product_key:
            continue
        moment = _aware_utc(observation.observed_at, "observed_at")
        if moment < start or moment >= end:
            continue
        rows.append(observation)
    amounts = [row.price.amount for row in _changes(rows)]
    if len(amounts) < rules.min_samples:
        return None
    middle = median(amounts)
    percent = drop_percent(middle, target.price.amount)
    if percent < rules.min_drop_percent:
        return None
    return PriceDropEvidence(
        candidate=candidate,
        median=Money(middle, variant.currency),
        drop_percent=percent,
        samples=len(amounts),
        lookback_days=rules.lookback_days,
    )
