"""Promotion vs. Possible Price Bug classification (ADR 0004, ADR 0005).

An Offer is a **Possible Price Bug** when any of these holds:

- its price is at least the configured extreme-discount percentage below a reference price given by
  the caller (today a Curated Item's expected resale price; the median of earlier prices belongs to
  the anomaly detector, not to this module);
- its text carries an explicit pricing-error signal (``"bug"``, ``"promobug"``, ``"price error"``,
  configured in ``classification.toml``), matched as whole words with accents and case folded,
  in the title, the payment terms, or the source text, each field on its own (never the coupon); or
- the retailer of its Canonical URL has a configured price ceiling (``store_max_price``, in the
  Offer's currency), its price is at or below it, and its title **starts** with one of the
  ``expensive_product_types`` (ADR 0117), as whole words with accents and case folded. A store name
  given only by the Source does not count. Only the start of the title is read: a "Suporte de Placa
  de Vídeo" is a cheap bracket, not a video card, but a "Monitor suporte" would be taken for a
  monitor. Both keys are optional, and without them this trigger does not exist.

Otherwise it is a **Promotion**. A Possible Price Bug is excluded from future historical baselines,
so one outlier never poisons anomaly detection; the price itself is still recorded. Its alert
carries a cancellation-risk warning (the store may cancel the order, so the item must not be resold
before it physically arrives); that text lives in the Formatter's catalog, not in the domain
(ADR 0031, ADR 0032).

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum
from fractions import Fraction

from uirasu.domain.money import CurrencyMismatchError, Money
from uirasu.domain.offer import Offer
from uirasu.domain.url import CanonicalUrl

__all__ = [
    "OfferClassification",
    "OfferKind",
    "Perk",
    "PerkKind",
    "PriceBugRules",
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
class PriceBugRules:
    """Configured triggers for a Possible Price Bug (from ``classification.toml``).

    ``store_max_price`` holds ``(retailer id, ceiling)`` pairs, kept sorted: equal rules compare
    and hash alike, nothing can change them, and ``dataclasses.asdict`` works.
    """

    extreme_discount_percent: Decimal
    signals: tuple[str, ...]
    store_max_price: tuple[tuple[str, Decimal], ...] = ()
    expensive_product_types: tuple[str, ...] = ()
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


@dataclass(frozen=True, slots=True)
class OfferClassification:
    """Promotion or Possible Price Bug, with the reasons and the baseline-isolation flag."""

    kind: OfferKind
    reasons: tuple[str, ...] = ()
    discount_percent: Decimal | None = None

    @property
    def is_possible_price_bug(self) -> bool:
        return self.kind is OfferKind.POSSIBLE_PRICE_BUG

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


def classify_offer(
    offer: Offer,
    rules: PriceBugRules,
    *,
    reference: Money | None = None,
    extra_text: str = "",
) -> OfferClassification:
    """Classify an Offer as a Promotion or a Possible Price Bug.

    ``reference`` is the price the discount is measured against (``None`` when the caller has
    none: only signals and the store ceiling can trigger then). ``extra_text`` is any source text
    beyond the title, such as the original post, where signals like ``"promobug"`` usually appear.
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
        drop = reference.amount - offer.price.amount
        # Compared as exact fractions: Decimal arithmetic rounds to the context precision, which
        # could tip an offer over the threshold.
        if Fraction(drop) * 100 >= Fraction(rules.extreme_discount_percent) * Fraction(
            reference.amount
        ):
            shown = (drop * _HUNDRED / reference.amount).quantize(Decimal("0.1"), ROUND_DOWN)
            reasons.append(
                f"price {offer.price.amount} is {shown}% below the reference {reference.amount} "
                f"(threshold {rules.extreme_discount_percent}%)"
            )
        discount = drop * _HUNDRED / reference.amount
    # Each field is searched on its own, so a phrase never spans two fields. The coupon is an
    # identifier, not text: a code like "BUG-10" is not a pricing-error signal.
    for text in (offer.title, offer.payment_terms, extra_text):
        signal = rules.signal_in(text) if text else None
        if signal is not None:
            reasons.append(f"pricing-error signal {signal!r}")
            break
    # The link says who sells it; ``offer.store`` may be only what the Source wrote.
    retailer = offer.url.retailer if offer.url is not None else None
    ceiling = rules.ceiling_for(retailer)
    if ceiling is not None and offer.price.amount <= ceiling:
        product_type = rules.expensive_type_of(offer.title)
        if product_type is not None:
            reasons.append(
                f"price {offer.price.amount} is at or below the {retailer} ceiling {ceiling} "
                f"for {product_type!r}"
            )
    kind = OfferKind.POSSIBLE_PRICE_BUG if reasons else OfferKind.PROMOTION
    return OfferClassification(kind=kind, reasons=tuple(reasons), discount_percent=discount)
