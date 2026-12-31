"""PriceHistoryRepository port (ADR 0004, ADR 0005, ADR 0014).

Every Offer observed from any Source is recorded under its Product Key: the Product becomes a
**Discovered Product** (first and last seen, last title, market) and each price becomes a
``PriceObservation`` that keeps its ``Money`` currency and its ``exclude_from_baseline`` flag.

``clean_observations`` is the only query the anomaly detector uses: it never returns an
observation flagged ``exclude_from_baseline`` (a Possible Price Bug, ADR 0005), so one outlier
cannot poison a baseline, and it returns one currency only, because a median across currencies is
meaningless. It returns whole observations (time and Source included), oldest first, so the
detector can tell five posts in one minute from five days of history.

Recording is idempotent: the same observation (Product Key, Source, time, and price) recorded twice
is stored once, so a replayed or re-polled post cannot inflate a baseline. A stored observation can
leave the baseline later (``exclude``) and never comes back; the flag also tells, after a restart,
that the price of a post was marked (``is_excluded``, ADR 0118). All times are stored and compared
in UTC.

The port is synchronous: its adapter is SQLite through the standard ``sqlite3`` module, whose calls
are local and short.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

from uirasu.domain.money import ISO_4217_MINOR_UNITS, Market, Money
from uirasu.domain.product_key import ProductKey
from uirasu.domain.url import CanonicalUrl

__all__ = [
    "DiscoveredProduct",
    "PriceHistoryRepository",
    "PriceObservation",
    "UnknownProductError",
]


class UnknownProductError(LookupError):
    """An observation was recorded for a Product that was never upserted."""


def check_currency(currency: object) -> str:
    """The currency, if it is an ISO 4217 code (uppercase), else ``ValueError``."""
    if not isinstance(currency, str) or currency not in ISO_4217_MINOR_UNITS:
        raise ValueError(f"currency must be an uppercase ISO 4217 code, got {currency!r}.")
    return currency


def aware_utc(moment: object, what: str) -> datetime:
    """``moment`` converted to UTC, if it is a timezone-aware datetime, else ``ValueError``."""
    return _aware_utc(moment, what)


def _aware_utc(moment: object, what: str) -> datetime:
    if not isinstance(moment, datetime) or moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"{what} must be a timezone-aware datetime.")
    return moment.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class PriceObservation:
    """One observed price of a Product, from one Source, at one time."""

    product_key: ProductKey
    price: Money
    observed_at: datetime
    source: str
    exclude_from_baseline: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.product_key, ProductKey):
            raise ValueError("product_key must be a ProductKey.")
        if not isinstance(self.price, Money) or not self.price.is_positive:
            raise ValueError("price must be positive Money.")
        object.__setattr__(self, "observed_at", _aware_utc(self.observed_at, "observed_at"))
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("source must be a non-empty identifier.")
        if not isinstance(self.exclude_from_baseline, bool):
            raise ValueError("exclude_from_baseline must be a bool.")


@dataclass(frozen=True, slots=True)
class DiscoveredProduct:
    """A Product seen through a Source, tracked so its price history can feed anomaly detection."""

    product_key: ProductKey
    title: str
    market: Market
    first_seen: datetime
    last_seen: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.product_key, ProductKey):
            raise ValueError("product_key must be a ProductKey.")
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValueError("title must be a non-empty string.")
        if not isinstance(self.market, Market):
            raise ValueError("market must be a Market.")
        first = _aware_utc(self.first_seen, "first_seen")
        last = _aware_utc(self.last_seen, "last_seen")
        if last < first:
            raise ValueError("last_seen must not be before first_seen.")
        object.__setattr__(self, "first_seen", first)
        object.__setattr__(self, "last_seen", last)


def title_words(text: str) -> frozenset[str]:
    """Fold accents and case, retaining punctuation as literal tokens (ADR 0022)."""
    folded = unicodedata.normalize("NFD", text.casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return frozenset(re.findall(r"[^\W_]+|[^\w\s]|_", plain))


@runtime_checkable
class PriceHistoryRepository(Protocol):
    """Discovered Products and their price observations."""

    def upsert_product(
        self, product_key: ProductKey, title: str, market: Market, seen_at: datetime
    ) -> DiscoveredProduct:
        """Create the Discovered Product, or widen its seen window.

        The title and market are those of the most recent sighting: an older sighting (a
        backfill) never replaces them.
        """
        ...

    def get_product(self, product_key: ProductKey) -> DiscoveredProduct | None:
        """The Discovered Product, or ``None`` if it was never seen."""
        ...

    def search_products(
        self, query: str, market: Market, *, limit: int
    ) -> tuple[DiscoveredProduct, ...]:
        """Match all words in the latest title, newest first, breaking ties by key."""
        ...

    def latest_urls(
        self, keys: Iterable[ProductKey], market: Market
    ) -> Mapping[ProductKey, CanonicalUrl]:
        """Newest store URL per Product in this Market, skipping affiliate shorteners."""
        ...

    def record(self, observation: PriceObservation) -> bool:
        """Store one observation; ``False`` when the same one was already stored.

        Raises:
            UnknownProductError: if the Product was never upserted.
        """
        ...

    def exclude(self, observation: PriceObservation) -> bool:
        """Flag the stored observation ``exclude_from_baseline``; ``False`` when nothing changed.

        It is found by its Product Key, Source, time and price, whatever flag ``observation`` has.
        """
        ...

    def is_excluded(self, observation: PriceObservation) -> bool:
        """Whether that same observation is stored and flagged ``exclude_from_baseline``."""
        ...

    def clean_observations(
        self, product_key: ProductKey, currency: str, *, since: datetime | None = None
    ) -> tuple[PriceObservation, ...]:
        """Observations in ``currency`` not flagged ``exclude_from_baseline``, oldest first.

        Raises:
            ValueError: if ``currency`` is not an ISO 4217 code or ``since`` is naive.
        """
        ...
