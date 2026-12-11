"""Three-level Seller Reliability: ``verified``, ``caution``, or ``unreported`` (ADR 0005).

- ``verified``: the retailer itself sells the item (a first-party seller, even with bad metrics),
  an official store when the retailer's floors accept official stores (the badge wins over the
  metrics), or the metrics the Source reported reach their floors (ADR 0026).
- ``caution``: a reported metric falls below its floor. The reason says which; automatic resale
  alerts are suppressed. A missing metric is skipped, never a reason for caution (ADR 0026).
- ``unreported``: the Source gave no usable seller data (common in Telegram posts), or none of the
  reported metrics has a configured floor. The Offer is kept, with a neutral reminder to check the
  seller before buying.

Pure and zero-I/O; standard library only (ADR 0013). The per-retailer floors come from
``sellers.toml`` through the configuration adapter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

__all__ = [
    "MAX_RATING",
    "ReliabilityLevel",
    "SellerInfo",
    "SellerReliability",
    "SellerThresholds",
    "evaluate_seller",
]

MAX_RATING = Decimal(5)


class ReliabilityLevel(StrEnum):
    """The three Seller Reliability levels."""

    VERIFIED = "verified"
    CAUTION = "caution"
    UNREPORTED = "unreported"


@dataclass(frozen=True, slots=True)
class SellerInfo:
    """Seller data a Source may provide; every field is optional."""

    name: str | None = None
    rating: Decimal | None = None
    sales: int | None = None
    official_store: bool | None = None

    def __post_init__(self) -> None:
        if self.name is not None:
            if not isinstance(self.name, str):
                raise ValueError("name must be a string or None.")
            object.__setattr__(self, "name", " ".join(self.name.split()) or None)
        if self.rating is not None and (
            not isinstance(self.rating, Decimal)
            or not self.rating.is_finite()
            or not Decimal(0) <= self.rating <= MAX_RATING
        ):
            raise ValueError(f"rating must be a Decimal from 0 to 5, got {self.rating!r}.")
        if self.sales is not None and (
            not isinstance(self.sales, int) or isinstance(self.sales, bool) or self.sales < 0
        ):
            raise ValueError(f"sales must be a non-negative int, got {self.sales!r}.")
        if self.official_store is not None and not isinstance(self.official_store, bool):
            raise ValueError("official_store must be a bool or None.")

    @property
    def has_metrics(self) -> bool:
        """Whether the Source reported any structured metric (rating or sales)."""
        return self.rating is not None or self.sales is not None


@dataclass(frozen=True, slots=True)
class SellerThresholds:
    """Effective floors for one retailer (``sellers.toml`` defaults merged with its overrides)."""

    first_party_sellers: frozenset[str] = field(default_factory=frozenset)
    min_rating: Decimal | None = None
    min_sales: int | None = None
    official_store_is_verified: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.first_party_sellers, str):
            raise ValueError("first_party_sellers must be a collection of names, not one string.")
        try:
            given = tuple(self.first_party_sellers)  # read once: a generator is single-use
        except TypeError:
            raise ValueError("first_party_sellers must be a collection of names.") from None
        if not all(isinstance(n, str) for n in given):
            raise ValueError("first_party_sellers must be a collection of names.")
        names = frozenset(" ".join(n.split()).casefold() for n in given)
        object.__setattr__(self, "first_party_sellers", names)
        if self.min_rating is not None and not (
            isinstance(self.min_rating, Decimal)
            and self.min_rating.is_finite()
            and Decimal(0) <= self.min_rating <= MAX_RATING
        ):
            raise ValueError(f"min_rating must be a Decimal from 0 to 5, got {self.min_rating!r}.")
        if not isinstance(self.official_store_is_verified, bool):
            raise ValueError("official_store_is_verified must be a bool.")
        if self.min_sales is not None and (
            not isinstance(self.min_sales, int)
            or isinstance(self.min_sales, bool)
            or self.min_sales < 0
        ):
            raise ValueError(f"min_sales must be a non-negative int, got {self.min_sales!r}.")

    @property
    def has_floors(self) -> bool:
        return self.min_rating is not None or self.min_sales is not None


@dataclass(frozen=True, slots=True)
class SellerReliability:
    """The evaluated level and a short, human-readable reason."""

    level: ReliabilityLevel
    reason: str

    @property
    def allows_automatic_resale_alert(self) -> bool:
        """``caution`` suppresses automatic resale alerts (ADR 0005)."""
        return self.level is not ReliabilityLevel.CAUTION


_CHECK_SELLER = "check the seller before buying"


def evaluate_seller(seller: SellerInfo | None, thresholds: SellerThresholds) -> SellerReliability:
    """Evaluate a seller against one retailer's thresholds.

    Order: first-party seller, then official store, then structured metrics against the floors.
    Missing seller data is ``unreported``, never ``caution`` and never discarded.
    """
    if not isinstance(thresholds, SellerThresholds):
        raise TypeError(f"expected SellerThresholds, got {type(thresholds).__name__}.")
    if seller is None:
        return SellerReliability(
            ReliabilityLevel.UNREPORTED, f"the source gave no seller data; {_CHECK_SELLER}"
        )
    if not isinstance(seller, SellerInfo):
        raise TypeError(f"expected SellerInfo or None, got {type(seller).__name__}.")
    if seller.name is not None and seller.name.casefold() in thresholds.first_party_sellers:
        return SellerReliability(
            ReliabilityLevel.VERIFIED, f"sold by the retailer itself ({seller.name})"
        )
    if seller.official_store and thresholds.official_store_is_verified:
        return SellerReliability(ReliabilityLevel.VERIFIED, "official store")
    if not seller.has_metrics:
        return SellerReliability(
            ReliabilityLevel.UNREPORTED, f"the source gave no seller metrics; {_CHECK_SELLER}"
        )
    if not thresholds.has_floors:
        return SellerReliability(
            ReliabilityLevel.UNREPORTED,
            f"no seller floors are configured for this retailer; {_CHECK_SELLER}",
        )
    # ADR 0026 (owner's choice c3): only the metrics the Source reported are checked; a floor
    # whose metric is missing is skipped instead of making the seller a caution.
    checks = []
    if thresholds.min_rating is not None and seller.rating is not None:
        checks.append(("rating", seller.rating >= thresholds.min_rating))
    if thresholds.min_sales is not None and seller.sales is not None:
        checks.append(("sales", seller.sales >= thresholds.min_sales))
    if not checks:
        return SellerReliability(
            ReliabilityLevel.UNREPORTED,
            f"the reported seller metrics have no configured floor; {_CHECK_SELLER}",
        )
    problems = []
    if any(name == "rating" and not ok for name, ok in checks):
        problems.append(f"rating {seller.rating} below floor {thresholds.min_rating}")
    if any(name == "sales" and not ok for name, ok in checks):
        problems.append(f"{seller.sales} sales below floor {thresholds.min_sales}")
    if problems:
        return SellerReliability(ReliabilityLevel.CAUTION, "; ".join(problems))
    checked = ", ".join(name for name, _ in checks)
    return SellerReliability(
        ReliabilityLevel.VERIFIED, f"the reported seller metrics meet their floors ({checked})"
    )
