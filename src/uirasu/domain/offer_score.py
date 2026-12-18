"""Explainable Offer Score from 0 to 100 for limited outlets (ADR 0048, ADR 0059).

The score is a weighted sum of five criteria, each first turned into a 0-100 sub-score on its own
fixed scale (ADR 0059):

- discount against the Product's own price history: 0 without discount, 100 at
  ``discount_full_at`` percent or more below its usual price, linear in between;
- **Seller Reliability**: fixed points for ``verified`` and ``caution``; ``unreported`` is missing;
- commission rate: 0% is 0, ``commission_full_at`` percent or more is 100, linear in between;
- community signal: purchase comments inside the Great Deal window (ADR 0030), 0 is 0 and
  ``community_full_at`` comments or more is 100, linear in between;
- store: fixed points per store; a store without points is missing.

A criterion without data is left out of the sum and the remaining weights are renormalized, so an
Offer is never penalized for missing data. Each score keeps its per-criterion breakdown (sub-score,
effective weight and points) so it can be explained. The score does not replace the Great Deal rule
of the general channel (ADR 0030).

Pure and zero-I/O; standard library only (ADR 0013). Weights and thresholds come from
``scoring.toml`` through the configuration adapter (ADR 0025).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction
from types import MappingProxyType

from uirasu.domain.seller import ReliabilityLevel

__all__ = [
    "MAX_POINTS",
    "Criterion",
    "CriterionScore",
    "OfferScore",
    "ScoreInputs",
    "ScoreRules",
    "ScoreWeights",
    "score_offer",
]

MAX_POINTS = Decimal(100)
_ZERO = Decimal(0)


class Criterion(StrEnum):
    """The five criteria of the Offer Score, in breakdown order."""

    DISCOUNT = "discount"
    SELLER_RELIABILITY = "seller_reliability"
    COMMISSION_RATE = "commission_rate"
    COMMUNITY_SIGNAL = "community_signal"
    STORE = "store"


def _check_points(name: str, value: object) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or not _ZERO <= value <= MAX_POINTS:
        raise ValueError(f"{name} must be a finite Decimal from 0 to 100")


def _check_positive(name: str, value: object) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ValueError(f"{name} must be a finite Decimal above 0")


@dataclass(frozen=True, slots=True)
class ScoreWeights:
    """Percentage share of each criterion; together they must total exactly 100."""

    discount: Decimal
    seller_reliability: Decimal
    commission_rate: Decimal
    community_signal: Decimal
    store: Decimal

    def __post_init__(self) -> None:
        for item in fields(self):
            _check_points(item.name, getattr(self, item.name))
        # Fraction, not Decimal: a context-rounded Decimal sum could hide a tiny excess.
        if sum(Fraction(getattr(self, item.name)) for item in fields(self)) != 100:
            raise ValueError("weights must sum to 100")

    def of(self, criterion: Criterion) -> Decimal:
        """The configured weight of ``criterion``."""
        value: Decimal = getattr(self, criterion.value)
        return value


@dataclass(frozen=True, slots=True)
class ScoreRules:
    """The weights and each criterion's fixed scale (ADR 0059)."""

    weights: ScoreWeights
    discount_full_at: Decimal = Decimal(50)
    verified_points: Decimal = Decimal(100)
    caution_points: Decimal = Decimal(20)
    commission_full_at: Decimal = Decimal(10)
    community_full_at: int = 2
    store_points: Mapping[str, Decimal] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.weights, ScoreWeights):
            raise ValueError("weights must be ScoreWeights")
        _check_positive("discount_full_at", self.discount_full_at)
        _check_positive("commission_full_at", self.commission_full_at)
        _check_points("verified_points", self.verified_points)
        _check_points("caution_points", self.caution_points)
        if self.caution_points > self.verified_points:
            raise ValueError("caution_points must not exceed verified_points")
        if (
            not isinstance(self.community_full_at, int)
            or isinstance(self.community_full_at, bool)
            or self.community_full_at < 1
        ):
            raise ValueError("community_full_at must be an int of at least 1")
        for store, points in self.store_points.items():
            if not isinstance(store, str) or not store:
                raise ValueError("store ids must be non-empty strings")
            _check_points(f"store_points[{store!r}]", points)
        object.__setattr__(self, "store_points", MappingProxyType(dict(self.store_points)))


@dataclass(frozen=True, slots=True)
class ScoreInputs:
    """What is known about one Offer; ``None`` means the criterion has no data.

    ``discount_percent`` is how far the price sits below the Product's usual price (the clean
    median of its own history, ADR 0069); a negative value (above the usual price) scores 0.
    ``purchase_comments`` counts the purchase comments inside the Great Deal window (ADR 0030).
    ``store`` is the retailer id, as in ``sellers.toml``.
    """

    discount_percent: Decimal | None = None
    seller_reliability: ReliabilityLevel | None = None
    commission_percent: Decimal | None = None
    purchase_comments: int | None = None
    store: str | None = None

    def __post_init__(self) -> None:
        for name in ("discount_percent", "commission_percent"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, Decimal) or not value.is_finite()):
                raise ValueError(f"{name} must be a finite Decimal or None")
        if self.commission_percent is not None and self.commission_percent < 0:
            raise ValueError("commission_percent must not be negative")
        if self.seller_reliability is not None and not isinstance(
            self.seller_reliability, ReliabilityLevel
        ):
            raise ValueError("seller_reliability must be a ReliabilityLevel or None")
        comments = self.purchase_comments
        if comments is not None and (
            not isinstance(comments, int) or isinstance(comments, bool) or comments < 0
        ):
            raise ValueError("purchase_comments must be a non-negative int or None")
        if self.store is not None and not isinstance(self.store, str):
            raise ValueError("store must be a string or None")


@dataclass(frozen=True, slots=True)
class CriterionScore:
    """One line of the breakdown: the sub-score, the weight it got after renormalization (percent)
    and the points it adds to the total (``sub_score * weight / 100``)."""

    criterion: Criterion
    sub_score: Decimal
    weight: Decimal
    points: Decimal


@dataclass(frozen=True, slots=True)
class OfferScore:
    """The total and its breakdown; ``missing`` lists the criteria left out for lack of data."""

    total: Decimal
    breakdown: tuple[CriterionScore, ...]
    missing: tuple[Criterion, ...]

    def of(self, criterion: Criterion) -> CriterionScore | None:
        """The breakdown line of ``criterion``, or ``None`` when it was left out."""
        return next((line for line in self.breakdown if line.criterion is criterion), None)


def _linear(value: Decimal, full_at: Decimal) -> Decimal:
    if value <= 0:
        return _ZERO
    if value >= full_at:
        return MAX_POINTS
    return value * MAX_POINTS / full_at


def _sub_scores(inputs: ScoreInputs, rules: ScoreRules) -> dict[Criterion, Decimal | None]:
    seller: Decimal | None = None
    if inputs.seller_reliability is ReliabilityLevel.VERIFIED:
        seller = rules.verified_points
    elif inputs.seller_reliability is ReliabilityLevel.CAUTION:
        seller = rules.caution_points
    return {
        Criterion.DISCOUNT: None
        if inputs.discount_percent is None
        else _linear(inputs.discount_percent, rules.discount_full_at),
        Criterion.SELLER_RELIABILITY: seller,
        Criterion.COMMISSION_RATE: None
        if inputs.commission_percent is None
        else _linear(inputs.commission_percent, rules.commission_full_at),
        Criterion.COMMUNITY_SIGNAL: None
        if inputs.purchase_comments is None
        else _linear(Decimal(inputs.purchase_comments), Decimal(rules.community_full_at)),
        Criterion.STORE: None if inputs.store is None else rules.store_points.get(inputs.store),
    }


def score_offer(inputs: ScoreInputs, rules: ScoreRules) -> OfferScore:
    """Score one Offer: sub-scores of the known criteria, weighted by their renormalized shares.

    With no known criterion, or only criteria weighted 0, the total is 0.
    """
    known = {c: s for c, s in _sub_scores(inputs, rules).items() if s is not None}
    missing = tuple(c for c in Criterion if c not in known)
    share = sum((rules.weights.of(c) for c in known), _ZERO)
    breakdown: list[CriterionScore] = []
    for criterion, sub_score in known.items():
        weight = rules.weights.of(criterion) * MAX_POINTS / share if share else _ZERO
        points = sub_score * weight / MAX_POINTS
        breakdown.append(CriterionScore(criterion, sub_score, weight, points))
    total = min(MAX_POINTS, sum((line.points for line in breakdown), _ZERO))
    return OfferScore(total, tuple(breakdown), missing)
