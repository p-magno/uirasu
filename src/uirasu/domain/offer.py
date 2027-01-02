"""Offer model, OfferNormalizer, and time-window Deduplicator (ADR 0007, ADR 0010).

An **Offer** is a time-bound commercial opportunity for a **Product** at a stated **Money** price,
observed from a **Source** at a specific time. ``OfferNormalizer`` turns the loose fields a Source
adapter extracts (``RawOffer``) into a validated ``Offer``: exact price in the market currency,
clean title, ``CanonicalUrl``, cascading ``ProductKey``, store, and coupon. ``Deduplicator`` drops
an Offer when the same Product was already admitted at the same price inside a time window.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from uirasu.domain.money import Market, Money, parse_price
from uirasu.domain.product_key import (
    ProductKey,
    ProductKeyError,
    ProductKeyKind,
    resolve_product_key,
    title_signature,
)
from uirasu.domain.url import CanonicalUrl, InvalidUrlError

__all__ = [
    "Deduplicator",
    "Offer",
    "OfferError",
    "OfferNormalizer",
    "RawOffer",
    "offer_is_product",
]

_MAX_TITLE_LENGTH = 300
_MAX_COUPON_LENGTH = 300
_MAX_REASON = 200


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
    suggested_niche: str | None = None
    personal_only: bool = False  # only the owner's personal Destinations (ADR 0111)
    personal_only_reason: str | None = None  # why the Source marked it, for the owner (ADR 0114)
    price_comparable: bool = False  # the Source read one clear price of one product (ADR 0118)
    price_item_unknown: bool = False  # a list: the price may be of another item (ADR 0120)

    def __post_init__(self) -> None:
        if not isinstance(self.title, str) or not self.title.strip():
            raise OfferError("title must be a non-empty string.")
        if len(self.title) > _MAX_TITLE_LENGTH:
            raise OfferError(f"title is longer than {_MAX_TITLE_LENGTH} characters.")
        for name in ("store", "coupon", "payment_terms", "suggested_niche"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise OfferError(f"{name} must be a non-empty string or None.")
        if not isinstance(self.personal_only, bool):
            raise OfferError(f"personal_only must be a bool, got {self.personal_only!r}.")
        if not isinstance(self.price_comparable, bool):
            raise OfferError(f"price_comparable must be a bool, got {self.price_comparable!r}.")
        if not isinstance(self.price_item_unknown, bool):
            raise OfferError(f"price_item_unknown must be a bool, got {self.price_item_unknown!r}.")
        reason = self.personal_only_reason
        if reason is not None:
            if not self.personal_only:
                raise OfferError("personal_only_reason is only for an Offer marked personal_only.")
            if not isinstance(reason, str) or not reason.strip() or len(reason) > _MAX_REASON:
                raise OfferError(
                    f"personal_only_reason must be text of at most {_MAX_REASON} characters."
                )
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
    valid_until: datetime | None = None
    suggested_niche: str | None = None  # used only when no Niche rule decides (ADR 0098)
    # The title is doubtful: only the owner's personal Destinations may get it (ADR 0111).
    personal_only: bool = False
    # Why the title is doubtful, in the owner's language: shown only to the owner (ADR 0114).
    personal_only_reason: str | None = None
    # The name is valid, the post is about one product in one capacity, and the price is clear in
    # its text: only then is it compared with the earlier prices of the product (ADR 0118).
    price_comparable: bool = False
    # The post lists several products and the Source could not tell which one the price belongs to:
    # only the personal alert says it (ADR 0120).
    price_item_unknown: bool = False
    # GS1 barcode (EAN/UPC/GTIN) returned by an official retail API (ADR 0007).
    gtin: str | None = None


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
        gtin = raw.gtin
        if gtin is not None and not isinstance(gtin, str):
            raise OfferError(f"gtin must be a string, got {type(gtin).__name__}.")
        try:
            product_key = resolve_product_key(url=url, title=title, gtin=gtin)
        except ProductKeyError as exc:
            raise OfferError(f"no Product Key for {title!r}: {exc}") from None
        store = _optional_text(raw.store, "store")
        coupon = _optional_text(raw.coupon, "coupon")
        if coupon is not None and len(coupon) > _MAX_COUPON_LENGTH:  # new posts only
            raise OfferError(f"coupon is longer than {_MAX_COUPON_LENGTH} characters.")
        return Offer(
            title=title,
            price=self._price(raw.price),
            market=self.market,
            product_key=product_key,
            source=source,
            observed_at=_aware_utc(raw.observed_at),
            url=url,
            store=store if store is not None else (url.retailer if url is not None else None),
            coupon=coupon,
            payment_terms=_optional_text(raw.payment_terms, "payment_terms"),
            suggested_niche=_optional_text(raw.suggested_niche, "suggested_niche"),
            personal_only=raw.personal_only,
            personal_only_reason=_optional_text(raw.personal_only_reason, "personal_only_reason"),
            price_comparable=raw.price_comparable,
            price_item_unknown=raw.price_item_unknown,
        )


_Admission = tuple[ProductKey, Money, bool]  # the last part: marked personal only


@dataclass
class Deduplicator:
    """Drops an Offer when the same Product at the same price was admitted within ``window``.

    The key is ``(ProductKey, Money)`` (ADR 0007, issue #18), so a price change is a new key and
    goes through, and the same product priced in another currency never collides. For each key
    the time of the last *admitted* Offer is kept:

    - an Offer observed before that time plus the window is a duplicate, which also covers late
      arrivals observed earlier than the admitted one (old news);
    - once the window has passed, the same product at the same price is admitted again;
    - an Offer marked personal only (ADR 0111) never uses up the window of the public ones: it is a
      duplicate of any admission, and a public Offer is a duplicate of public admissions only;
    - suppressed duplicates do not extend the window, so a deal that keeps being reposted is
      announced once per window instead of being silenced forever.

    Offers carry their Sources' clocks, which can be wrong, so admitting an Offer never expires
    other keys. Memory is bounded by ``max_entries`` instead (the oldest admissions are dropped
    first), and ``prune(now)`` forgets expired keys using the caller's trusted clock.
    """

    window: timedelta
    max_entries: int = 100_000
    _last: dict[_Admission, datetime] = field(default_factory=dict, repr=False)
    _heap: list[tuple[datetime, int, _Admission]] = field(default_factory=list, repr=False)
    _sequence: int = field(default=0, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.window, timedelta) or self.window <= timedelta(0):
            raise ValueError("window must be a positive timedelta.")
        if (
            not isinstance(self.max_entries, int)
            or isinstance(self.max_entries, bool)
            or self.max_entries < 1
        ):
            raise ValueError("max_entries must be a positive int.")

    def is_duplicate(self, offer: Offer) -> bool:
        """Whether ``offer`` would be dropped now (does not change any state)."""
        if not isinstance(offer, Offer):
            raise TypeError(f"expected Offer, got {type(offer).__name__}.")
        return self._recent(offer, False) or (offer.personal_only and self._recent(offer, True))

    def has_personal_only_twin(self, offer: Offer) -> bool:
        """Whether the same Product at the same price was admitted as personal only (ADR 0111)."""
        return self._recent(offer, True)

    def _recent(self, offer: Offer, personal_only: bool) -> bool:
        admitted_at = self._last.get((*offer.dedup_key, personal_only))
        return admitted_at is not None and offer.observed_at < admitted_at + self.window

    def admit(self, offer: Offer) -> bool:
        """Record ``offer`` and return ``True`` when it is new, ``False`` when it is a duplicate."""
        if self.is_duplicate(offer):
            return False
        key = (*offer.dedup_key, offer.personal_only)
        self._last[key] = offer.observed_at
        self._sequence += 1
        heapq.heappush(self._heap, (offer.observed_at, self._sequence, key))
        while len(self._last) > self.max_entries:
            admitted_at, _, oldest = heapq.heappop(self._heap)
            if self._last.get(oldest) == admitted_at:
                del self._last[oldest]
        if len(self._heap) > 2 * len(self._last) + 16:
            self._rebuild_heap()
        return True

    def _rebuild_heap(self) -> None:
        # Re-admitted keys leave their old entries in the heap; drop them so it stays O(len).
        self._heap = [(t, seq, k) for t, seq, k in self._heap if self._last.get(k) == t]
        heapq.heapify(self._heap)

    def prune(self, now: datetime) -> int:
        """Forget every key admitted a full window before ``now`` (the caller's clock)."""
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be a timezone-aware datetime.")
        cutoff = now.astimezone(UTC) - self.window
        stale = [key for key, admitted_at in self._last.items() if admitted_at <= cutoff]
        for key in stale:
            del self._last[key]
        self._rebuild_heap()
        return len(stale)

    def __len__(self) -> int:
        return len(self._last)


def offer_is_product(offer: Offer, market: Market, product_keys: frozenset[ProductKey]) -> bool:
    """Whether ``offer`` is the product identified by ``product_keys``, in ``market`` (ADR 0007).

    It matches through the Offer's own Product Key (a GTIN or the store's native ID), or, when the
    keys include title keys (aliases for linkless posts and stores without native IDs), through the
    signature of the Offer title, so a title alias also matches an Offer that carries a store link.
    """
    if offer.market != market:
        return False
    if offer.product_key in product_keys:
        return True
    if not any(k.kind is ProductKeyKind.TITLE for k in product_keys):
        return False
    try:
        alias = ProductKey(ProductKeyKind.TITLE, title_signature(offer.title))
    except ProductKeyError:
        return False
    return alias in product_keys
