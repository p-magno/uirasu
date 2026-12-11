"""Promotion vs. Possible Price Bug classification (ADR 0004, ADR 0005).

An Offer is a **Possible Price Bug** when either:

- its price is at least the configured extreme-discount percentage below a reference price (the
  historical median from ``v0.2.0``, or a Curated Item's expected resale price), or
- its text carries an explicit pricing-error signal (``"bug"``, ``"promobug"``, ``"price error"``,
  configured in ``classification.toml``), matched as whole words with accents and case folded.

Otherwise it is a **Promotion**. A Possible Price Bug is excluded from future historical baselines,
so one outlier never poisons anomaly detection, and carries a cancellation-risk warning: the store
may cancel the order, so the item must not be resold before it physically arrives.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from uirasu.domain.money import Money
from uirasu.domain.offer import Offer

__all__ = [
    "PRICE_BUG_WARNING",
    "OfferClassification",
    "OfferKind",
    "PriceBugRules",
    "classify_offer",
]

PRICE_BUG_WARNING = (
    "Possible price bug: the store may cancel the order. "
    "Do not resell or promise the item before it physically arrives."
)
_HUNDRED = Decimal(100)
_WORD_RE = re.compile(r"[a-z0-9]+")


def _words(text: str) -> tuple[str, ...]:
    decomposed = unicodedata.normalize("NFKD", text)
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    return tuple(_WORD_RE.findall(folded))


def _contains(words: tuple[str, ...], phrase: tuple[str, ...]) -> bool:
    size = len(phrase)
    return any(words[i : i + size] == phrase for i in range(len(words) - size + 1))


class OfferKind(StrEnum):
    """The two pricing classifications of an Offer."""

    PROMOTION = "promotion"
    POSSIBLE_PRICE_BUG = "possible_price_bug"


@dataclass(frozen=True, slots=True)
class PriceBugRules:
    """Configured triggers for a Possible Price Bug (from ``classification.toml``)."""

    extreme_discount_percent: Decimal
    signals: tuple[str, ...]
    _signal_words: tuple[tuple[str, tuple[str, ...]], ...] = field(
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
        if isinstance(self.signals, str):
            raise ValueError("signals must be a collection of phrases, not one string.")
        signals = tuple(self.signals)
        compiled = []
        for signal in signals:
            if not isinstance(signal, str) or not _words(signal):
                raise ValueError(f"every signal needs letters or digits, got {signal!r}.")
            compiled.append((signal, _words(signal)))
        object.__setattr__(self, "signals", signals)
        object.__setattr__(self, "_signal_words", tuple(compiled))

    def signal_in(self, text: str) -> str | None:
        """The first configured signal found in ``text``, or ``None``."""
        words = _words(text)
        return next((s for s, phrase in self._signal_words if _contains(words, phrase)), None)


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

    @property
    def risk_warning(self) -> str | None:
        """The cancellation and physical-receipt warning, only for a Possible Price Bug."""
        return PRICE_BUG_WARNING if self.is_possible_price_bug else None


def _discount_percent(price: Money, reference: Money) -> Decimal:
    if not isinstance(reference, Money):
        raise TypeError(f"reference must be Money, got {type(reference).__name__}.")
    if reference.currency != price.currency:
        raise ValueError(
            f"reference currency {reference.currency} does not match the offer's {price.currency}."
        )
    if not reference.is_positive:
        raise ValueError(f"reference must be greater than zero, got {reference}.")
    return (reference.amount - price.amount) / reference.amount * _HUNDRED


def classify_offer(
    offer: Offer,
    rules: PriceBugRules,
    *,
    reference: Money | None = None,
    extra_text: str = "",
) -> OfferClassification:
    """Classify an Offer as a Promotion or a Possible Price Bug.

    ``reference`` is the price the discount is measured against (``None`` when the caller has
    none: only signals can trigger then). ``extra_text`` is any source text beyond the title, such
    as the original post, where signals like ``"promobug"`` usually appear.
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
        discount = _discount_percent(offer.price, reference)
        if discount >= rules.extreme_discount_percent:
            reasons.append(
                f"price {offer.price.amount} is {discount.quantize(Decimal('0.1'))}% below the "
                f"reference {reference.amount} (threshold {rules.extreme_discount_percent}%)"
            )
    texts = " ".join(t for t in (offer.title, offer.coupon, offer.payment_terms, extra_text) if t)
    signal = rules.signal_in(texts)
    if signal is not None:
        reasons.append(f"pricing-error signal {signal!r}")
    kind = OfferKind.POSSIBLE_PRICE_BUG if reasons else OfferKind.PROMOTION
    return OfferClassification(kind=kind, reasons=tuple(reasons), discount_percent=discount)
