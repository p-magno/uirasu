"""Promotion vs. Possible Price Bug classification (ADR 0004, ADR 0005).

An Offer is a **Possible Price Bug** when either of these holds:

- its price is at least the configured extreme-discount percentage below a reference price given by
  the caller (today a Curated Item's expected resale price; the median of earlier prices is never
  this reference: the anomaly detector reads it, and so does the usual price below);
- its text carries an explicit pricing-error signal (``"bug"``, ``"promobug"``, ``"price error"``,
  configured in ``classification.toml``), matched as whole words with accents and case folded,
  in the title, the payment terms, or the source text, each field on its own (never the coupon).

Otherwise it is a **Promotion**. Its price alone may still look like a mistake, and then it gets a
**price mark** (``marked_by_price``) and keeps its kind (ADR 0117), when either of these holds:

- the retailer of its Canonical URL has a configured price ceiling (``store_max_price``, in the
  Offer's currency), its price is at or below it, and its title **starts** with one of the
  ``expensive_product_types`` (ADR 0117), as whole words with accents and case folded. A store name
  given only by the Source does not count. Only the start of the title is read: a "Suporte de Placa
  de Vídeo" is a cheap bracket, not a video card, but a "Monitor suporte" would be taken for a
  monitor. Both keys are optional, and without them this trigger does not exist; or
- the Source says its price can be compared (``price_comparable``) and it is at least the same
  extreme-discount percentage below the **usual price** of the same product at the same store: the
  median of its earlier clean prices, when they are enough and close to one another (``history``,
  ADR 0118). Without that section this trigger does not exist.

A Possible Price Bug and a marked price are excluded from future historical baselines, so one
outlier never poisons anomaly detection; the price itself is still recorded. Their alerts carry the
same warning (a mistake in the post, or an order the store may cancel); that text lives in the
Formatter's catalog, not in the domain (ADR 0031, ADR 0032). The mark changes nothing else: the
Offer goes where a Promotion goes.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum
from fractions import Fraction

from uirasu.domain.anomaly import Observation, clean_baseline, median
from uirasu.domain.money import CurrencyMismatchError, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKeyKind
from uirasu.domain.url import CanonicalUrl

__all__ = [
    "OfferClassification",
    "OfferKind",
    "Perk",
    "PerkKind",
    "PriceBugRules",
    "PriceHistoryRules",
    "classify_offer",
    "classify_perk",
]

_HUNDRED = Decimal(100)
# Apostrophes stay inside words, so "Bug's Life" is not the signal "bug".
_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)*")
_STORE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _words(text: str) -> tuple[str, ...]:
    decomposed = unicodedata.normalize("NFKD", text)
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    return tuple(_WORD_RE.findall(folded.replace("\u2019", "'")))


def _contains(words: tuple[str, ...], phrase: tuple[str, ...]) -> bool:
    size = len(phrase)
    return any(words[i : i + size] == phrase for i in range(len(words) - size + 1))


def _phrases(name: str, phrases: Iterable[str]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Each configured phrase with its words; ``name`` is the key an error points at."""
    if isinstance(phrases, str):
        raise ValueError(f"{name} must be a collection of phrases, not one string.")
    compiled = []
    for phrase in phrases:
        if not isinstance(phrase, str) or not (words := _words(phrase)):
            raise ValueError(f"every phrase of {name} needs letters or digits, got {phrase!r}.")
        compiled.append((phrase, words))
    return tuple(compiled)


class PerkKind(StrEnum):
    FREE_GAME = "free_game"
    SUBSCRIPTION = "subscription"
    APP_PROMOTION = "app_promotion"


@dataclass(frozen=True, slots=True)
class Perk:
    """A benefit with no Product or price (ADR 0058)."""

    title: str
    link: CanonicalUrl
    kind: PerkKind
    valid_until: datetime | None = None

    def __post_init__(self) -> None:
        if not self.title.strip() or len(self.title) > 300:
            raise ValueError("invalid Perk title")
        if not isinstance(self.link, CanonicalUrl) or not isinstance(self.kind, PerkKind):
            raise ValueError("expected a canonical link and Perk kind")
        if self.valid_until is not None and self.valid_until.utcoffset() is None:
            raise ValueError("Perk validity must include a time zone")


def classify_perk(title: str, rules: dict[PerkKind, tuple[str, ...]]) -> PerkKind | None:
    """Match whole phrases in declaration order, independently of the item's Niche."""
    words = _words(title)
    for kind, signals in rules.items():
        for signal in signals:
            if (phrase := _words(signal)) and _contains(words, phrase):
                return kind
    return None


class OfferKind(StrEnum):
    """The two pricing classifications of an Offer."""

    PROMOTION = "promotion"
    POSSIBLE_PRICE_BUG = "possible_price_bug"


@dataclass(frozen=True, slots=True)
class PriceHistoryRules:
    """Which earlier prices of a Product make its usual price (``[price_bug.history]``)."""

    min_samples: int
    lookback_days: int
    max_spread: Decimal  # the highest of them is at most this many times the lowest

    def __post_init__(self) -> None:
        for name in ("min_samples", "lookback_days"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive int, got {value!r}.")
        spread = self.max_spread
        if not isinstance(spread, Decimal) or not spread.is_finite() or spread < 1:
            raise ValueError(f"max_spread must be a finite Decimal of at least 1, got {spread!r}.")

    @property
    def lookback(self) -> timedelta:
        return timedelta(days=self.lookback_days)

    def usual_price(
        self, offer: Offer, history: Iterable[Observation]
    ) -> tuple[Decimal, int] | None:
        """``(median, samples)`` of ``offer``'s Product before it, or ``None`` to abstain."""
        since = offer.observed_at - self.lookback
        prices = clean_baseline(offer, (o for o in history if o.observed_at >= since))
        if len(prices) < self.min_samples:
            return None  # too little history
        if Fraction(max(prices)) > Fraction(self.max_spread) * Fraction(min(prices)):
            return None  # the price moves too much, or the key covers more than one variant
        return median(prices), len(prices)


@dataclass(frozen=True, slots=True)
class PriceBugRules:
    """Configured triggers for a Possible Price Bug (from ``classification.toml``).

    ``store_max_price`` holds ``(retailer id, ceiling)`` pairs, kept sorted: equal rules compare
    and hash alike, nothing can change them, and ``dataclasses.asdict`` works.
    """

    extreme_discount_percent: Decimal
    signals: tuple[str, ...]
    store_max_price: tuple[tuple[str, Decimal], ...] = ()
    expensive_product_types: tuple[str, ...] = ()
    history: PriceHistoryRules | None = None
    _signal_words: tuple[tuple[str, tuple[str, ...]], ...] = field(
        init=False, repr=False, compare=False
    )
    _type_words: tuple[tuple[str, tuple[str, ...]], ...] = field(
        init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if not (
            isinstance(self.extreme_discount_percent, Decimal)
            and self.extreme_discount_percent.is_finite()
            and Decimal(0) < self.extreme_discount_percent < _HUNDRED
        ):
            raise ValueError(
                "extreme_discount_percent must be a Decimal between 0 and 100 (exclusive), "
                f"got {self.extreme_discount_percent!r}."
            )
        signal_words = _phrases("signals", self.signals)
        if not signal_words:
            raise ValueError("signals must have at least one phrase.")
        type_words = _phrases("expensive_product_types", self.expensive_product_types)
        try:
            ceilings = dict(self.store_max_price)
        except (TypeError, ValueError):
            raise TypeError("store_max_price must be pairs of a store id and a Decimal.") from None
        for store_id, ceiling in ceilings.items():
            if not isinstance(store_id, str) or not _STORE_ID_RE.match(store_id):
                raise ValueError(
                    f"store_max_price key must be a lowercase store identifier, got {store_id!r}."
                )
            if (
                isinstance(ceiling, bool)
                or not isinstance(ceiling, Decimal)
                or not ceiling.is_finite()
                or ceiling <= Decimal(0)
            ):
                raise ValueError(
                    f"store_max_price[{store_id!r}] must be a positive Decimal, got {ceiling!r}."
                )
        if ceilings and not type_words:
            raise ValueError(
                "store_max_price needs expensive_product_types: a ceiling alone cannot tell a "
                "pricing mistake from a cheap accessory."
            )
        if self.history is not None and not isinstance(self.history, PriceHistoryRules):
            raise TypeError(
                f"history must be PriceHistoryRules or None, got {type(self.history).__name__}."
            )
        object.__setattr__(self, "signals", tuple(signal for signal, _ in signal_words))
        object.__setattr__(self, "store_max_price", tuple(sorted(ceilings.items())))
        object.__setattr__(self, "expensive_product_types", tuple(kind for kind, _ in type_words))
        object.__setattr__(self, "_signal_words", signal_words)
        object.__setattr__(self, "_type_words", type_words)

    def signal_in(self, text: str) -> str | None:
        """The first configured signal found in ``text``, or ``None``."""
        words = _words(text)
        return next((s for s, phrase in self._signal_words if _contains(words, phrase)), None)

    def ceiling_for(self, retailer: str | None) -> Decimal | None:
        """The ceiling configured for a ``CanonicalUrl.retailer``, or ``None``."""
        return next((c for store_id, c in self.store_max_price if store_id == retailer), None)

    def expensive_type_of(self, title: str) -> str | None:
        """The configured product type ``title`` starts with, or ``None``."""
        words = _words(title)
        return next((t for t, phrase in self._type_words if words[: len(phrase)] == phrase), None)

    def lookback_for(self, offer: Offer) -> timedelta | None:
        """How far back the usual price of ``offer`` reads, or ``None`` when it is not compared.

        Only a price the Source called comparable is, and only under a retailer's own identifier:
        that key names one product of one store, while a title may join two (ADR 0118).
        """
        comparable = offer.price_comparable and offer.product_key.kind is ProductKeyKind.NATIVE
        return self.history.lookback if self.history is not None and comparable else None

    def usual_price(
        self, offer: Offer, history: Iterable[Observation]
    ) -> tuple[Decimal, int] | None:
        """The usual price of ``offer`` and how many prices made it, or ``None``."""
        if self.history is None or self.lookback_for(offer) is None:
            return None
        return self.history.usual_price(offer, history)


@dataclass(frozen=True, slots=True)
class OfferClassification:
    """Promotion or Possible Price Bug, with the reasons and the baseline-isolation flag.

    ``marked_by_price`` is the price mark: the price alone looks like a mistake (ADR 0117). It never
    changes ``kind``, so the Offer keeps every Destination a Promotion has.
    """

    kind: OfferKind
    reasons: tuple[str, ...] = ()
    discount_percent: Decimal | None = None
    marked_by_price: bool = False

    @property
    def is_possible_price_bug(self) -> bool:
        """Whether its alerts carry the warning: by its kind or by its price mark."""
        return self.kind is OfferKind.POSSIBLE_PRICE_BUG or self.marked_by_price

    @property
    def exclude_from_baseline(self) -> bool:
        """A Possible Price Bug never enters the historical baseline (ADR 0005)."""
        return self.is_possible_price_bug


def _check_reference(price: Money, reference: Money) -> None:
    if not isinstance(reference, Money):
        raise TypeError(f"reference must be Money, got {type(reference).__name__}.")
    if reference.currency != price.currency:
        raise CurrencyMismatchError(
            f"reference currency {reference.currency} does not match the offer's {price.currency}."
        )
    if not reference.is_positive:
        raise ValueError(f"reference must be greater than zero, got {reference}.")


def _extreme_drop(
    price: Decimal, usual: Decimal, name: str, rules: PriceBugRules, of: str = ""
) -> str | None:
    """Why ``price`` is an extreme discount from ``usual``, or ``None`` when it is not one."""
    # Subtracted and compared as exact fractions: Decimal arithmetic rounds to the context
    # precision, which could tip an offer over the threshold.
    drop = Fraction(usual) - Fraction(price)
    if drop * 100 < Fraction(rules.extreme_discount_percent) * Fraction(usual):
        return None
    shown = ((usual - price) * _HUNDRED / usual).quantize(Decimal("0.1"), ROUND_DOWN)
    return (
        f"price {price} is {shown}% below the {name} {usual}{of} "
        f"(threshold {rules.extreme_discount_percent}%)"
    )


def _price_marks(
    offer: Offer, rules: PriceBugRules, history: Iterable[Observation]
) -> tuple[str, ...]:
    """Why the price alone looks like a mistake: the store ceiling, then the usual price."""
    marks = []
    price = offer.price.amount
    # The link says who sells it; ``offer.store`` may be only what the Source wrote.
    retailer = offer.url.retailer if offer.url is not None else None
    ceiling = rules.ceiling_for(retailer)
    if ceiling is not None and price <= ceiling:
        product_type = rules.expensive_type_of(offer.title)
        if product_type is not None:
            marks.append(
                f"price {price} is at or below the {retailer} ceiling {ceiling} "
                f"for {product_type!r}"
            )
    usual = rules.usual_price(offer, history)
    if usual is not None:
        middle, samples = usual
        steep = _extreme_drop(price, middle, "usual price", rules, f" of {samples} earlier prices")
        if steep is not None:
            marks.append(steep)
    return tuple(marks)


def classify_offer(
    offer: Offer,
    rules: PriceBugRules,
    *,
    reference: Money | None = None,
    extra_text: str = "",
    history: Iterable[Observation] = (),
) -> OfferClassification:
    """Classify an Offer as a Promotion or a Possible Price Bug, and mark a price like a mistake.

    ``reference`` is the price the discount is measured against (``None`` when the caller has
    none). ``extra_text`` is any source text beyond the title, such as the original post, where
    signals like ``"promobug"`` usually appear. ``history`` is what the usual price reads: it
    ignores observations of other Products, later ones, price bugs, and those outside its window.
    """
    if not isinstance(offer, Offer):
        raise TypeError(f"expected Offer, got {type(offer).__name__}.")
    if not isinstance(rules, PriceBugRules):
        raise TypeError(f"expected PriceBugRules, got {type(rules).__name__}.")
    if not isinstance(extra_text, str):
        raise TypeError("extra_text must be a string.")
    reasons = []
    discount = None
    if reference is not None:
        _check_reference(offer.price, reference)
        steep = _extreme_drop(offer.price.amount, reference.amount, "reference", rules)
        if steep is not None:
            reasons.append(steep)
        discount = (reference.amount - offer.price.amount) * _HUNDRED / reference.amount
    # Each field is searched on its own, so a phrase never spans two fields. The coupon is an
    # identifier, not text: a code like "BUG-10" is not a pricing-error signal.
    for text in (offer.title, offer.payment_terms, extra_text):
        signal = rules.signal_in(text) if text else None
        if signal is not None:
            reasons.append(f"pricing-error signal {signal!r}")
            break
    marks = _price_marks(offer, rules, history)
    return OfferClassification(
        kind=OfferKind.POSSIBLE_PRICE_BUG if reasons else OfferKind.PROMOTION,
        reasons=(*reasons, *marks),
        discount_percent=discount,
        marked_by_price=bool(marks),
    )
