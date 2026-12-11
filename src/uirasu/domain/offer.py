"""Offer model, OfferNormalizer, and time-window Deduplicator (ADR 0007, ADR 0010).

An **Offer** is a time-bound commercial opportunity for a **Product** at a stated **Money** price,
observed from a **Source** at a specific time. ``OfferNormalizer`` turns the loose fields a Source
adapter extracts (``RawOffer``) into a validated ``Offer``: exact price in the market currency,
clean title, ``CanonicalUrl``, cascading ``ProductKey``, store, and coupon. ``Deduplicator`` drops
an Offer when the same Product was already admitted at the same price inside a time window.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from uirasu.domain.money import Market, Money, parse_price
from uirasu.domain.product_key import ProductKey, ProductKeyError, resolve_product_key
from uirasu.domain.url import CanonicalUrl, InvalidUrlError

__all__ = [
    "Deduplicator",
    "Offer",
    "OfferError",
    "OfferNormalizer",
    "RawOffer",
]

_MAX_TITLE_LENGTH = 300


class OfferError(ValueError):
    """Raised when raw offer data cannot become a valid Offer."""


def _optional_text(value: str | None, what: str) -> str | None:
    """Whitespace collapsed; ``None`` for missing or blank text."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise OfferError(f"{what} must be a string, got {type(value).__name__}.")
    return " ".join(value.split()) or None


def _required_text(value: str | None, what: str) -> str:
    cleaned = _optional_text(value, what)
    if cleaned is None:
        raise OfferError(f"{what} must not be empty.")
    return cleaned


def _aware_utc(moment: datetime) -> datetime:
    if not isinstance(moment, datetime):
        raise OfferError(f"observed_at must be a datetime, got {type(moment).__name__}.")
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise OfferError("observed_at must be timezone-aware (naive times are ambiguous).")
    return moment.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class Offer:
    """A validated Offer; build it with ``OfferNormalizer`` from a ``RawOffer``."""

    title: str
    price: Money
    market: Market
    product_key: ProductKey
    source: str
    observed_at: datetime
    url: CanonicalUrl | None = None
    store: str | None = None
    coupon: str | None = None
    payment_terms: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.title, str) or not self.title.strip():
            raise OfferError("title must be a non-empty string.")
        if not isinstance(self.price, Money):
            raise OfferError(f"price must be Money, got {type(self.price).__name__}.")
        if not self.price.is_positive:
            raise OfferError(f"price must be greater than zero, got {self.price}.")
        if not isinstance(self.market, Market):
            raise OfferError(f"market must be a Market, got {type(self.market).__name__}.")
        if self.price.currency != self.market.currency:
            raise OfferError(
                f"price currency {self.price.currency} does not match market "
                f"{self.market.country} ({self.market.currency})."
            )
        if not isinstance(self.product_key, ProductKey):
            raise OfferError("product_key must be a ProductKey.")
        if not isinstance(self.source, str) or not self.source.strip():
            raise OfferError("source must be a non-empty identifier.")
        if self.url is not None and not isinstance(self.url, CanonicalUrl):
            raise OfferError("url must be a CanonicalUrl or None.")
        object.__setattr__(self, "observed_at", _aware_utc(self.observed_at))

    @property
    def dedup_key(self) -> tuple[ProductKey, Money]:
        """The identity used for deduplication: the same Product at the same price."""
        return (self.product_key, self.price)


@dataclass(frozen=True, slots=True)
class RawOffer:
    """Loose offer fields as a Source adapter extracted them, before normalization."""

    title: str
    price: str | Decimal | Money
    source: str
    observed_at: datetime
    url: str | CanonicalUrl | None = None
    store: str | None = None
    coupon: str | None = None
    payment_terms: str | None = None


@dataclass(frozen=True, slots=True)
class OfferNormalizer:
    """Turns ``RawOffer`` values of one ``Market`` into validated ``Offer`` values."""

    market: Market

    def __post_init__(self) -> None:
        if not isinstance(self.market, Market):
            raise OfferError(f"market must be a Market, got {type(self.market).__name__}.")

    def _price(self, price: str | Decimal | Money) -> Money:
        if not isinstance(price, str | Decimal | Money):
            raise OfferError(f"price must be text, Decimal, or Money, got {type(price).__name__}.")
        try:
            if isinstance(price, Money):
                money = price
            elif isinstance(price, Decimal):
                money = Money(price, self.market.currency)
            else:
                money = parse_price(price, self.market)
        except ValueError as exc:  # MoneyError and Decimal problems are ValueErrors
            raise OfferError(f"invalid price {price!r}: {exc}") from None
        if money.currency != self.market.currency:
            raise OfferError(
                f"price currency {money.currency} does not match market "
                f"{self.market.country} ({self.market.currency})."
            )
        if not money.is_positive:
            raise OfferError(f"price must be greater than zero, got {money}.")
        return money

    def normalize(self, raw: RawOffer) -> Offer:
        """Validate and normalize one raw offer.

        Raises:
            OfferError: on an empty or overlong title, a zero, negative, or unparsable price, a
                currency from another market, an invalid URL, a naive ``observed_at``, or when no
                Product Key can be resolved.
        """
        if not isinstance(raw, RawOffer):
            raise OfferError(f"expected RawOffer, got {type(raw).__name__}.")
        title = _required_text(raw.title, "title")
        if len(title) > _MAX_TITLE_LENGTH:
            raise OfferError(f"title is longer than {_MAX_TITLE_LENGTH} characters.")
        source = _required_text(raw.source, "source")
        try:
            url = (
                raw.url
                if isinstance(raw.url, CanonicalUrl) or raw.url is None
                else CanonicalUrl.parse(raw.url)
            )
        except InvalidUrlError as exc:
            raise OfferError(f"invalid url: {exc}") from None
        try:
            product_key = resolve_product_key(url=url, title=title)
        except ProductKeyError as exc:
            raise OfferError(f"no Product Key for {title!r}: {exc}") from None
        store = _optional_text(raw.store, "store")
        return Offer(
            title=title,
            price=self._price(raw.price),
            market=self.market,
            product_key=product_key,
            source=source,
            observed_at=_aware_utc(raw.observed_at),
            url=url,
            store=store if store is not None else (url.retailer if url is not None else None),
            coupon=_optional_text(raw.coupon, "coupon"),
            payment_terms=_optional_text(raw.payment_terms, "payment_terms"),
        )


@dataclass
class Deduplicator:
    """Admits an Offer unless the same Product was admitted at the same price within ``window``.

    For each Product Key it remembers the price and time of the last *admitted* Offer:

    - same price inside the window: duplicate (not admitted);
    - a different price: admitted, even if it returns to an older price (it is news again);
    - the window expired since the last admitted Offer: admitted again.

    Suppressed duplicates do not extend the window, so a deal that keeps being reposted is
    announced again once per window instead of being silenced forever. Times are compared in both
    directions, so an Offer observed slightly out of order is still recognized.
    """

    window: timedelta
    _last: dict[ProductKey, tuple[Money, datetime]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.window, timedelta) or self.window <= timedelta(0):
            raise ValueError("window must be a positive timedelta.")

    def is_duplicate(self, offer: Offer) -> bool:
        """Whether ``offer`` would be dropped now (does not change any state)."""
        last = self._last.get(offer.product_key)
        if last is None:
            return False
        price, admitted_at = last
        return price == offer.price and abs(offer.observed_at - admitted_at) < self.window

    def admit(self, offer: Offer) -> bool:
        """Record ``offer`` and return ``True`` when it is new, ``False`` when it is a duplicate."""
        if not isinstance(offer, Offer):
            raise TypeError(f"expected Offer, got {type(offer).__name__}.")
        if self.is_duplicate(offer):
            return False
        self._last[offer.product_key] = (offer.price, offer.observed_at)
        return True

    def prune(self, now: datetime) -> int:
        """Forget Products last admitted a full window before ``now``; returns how many."""
        cutoff = _aware_utc(now) - self.window
        stale = [key for key, (_, admitted_at) in self._last.items() if admitted_at <= cutoff]
        for key in stale:
            del self._last[key]
        return len(stale)

    def __len__(self) -> int:
        return len(self._last)
