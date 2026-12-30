"""The Great Deal policy for great-deals-only Routing Rules (ADR 0030).

A **Great Deal** is an Offer good enough for the general channel. It is any of, checked in this
order (the first two are decided as soon as the Offer arrives):

1. **Target price:** the Offer is a product the owner lists (by Product Key or title alias, in the
   same Market) and its price is at or below the listed target, in the same currency;
2. **Possible Price Bug** (ADR 0005), from the kind of the Offer's classification: a price mark on
   a Promotion (ADR 0117) is not one;
3. **Price drop:** the price is at least ``min_drop_percent`` below the clean median of the
   Product's own price history (at least ``min_samples`` earlier observations, never a Possible
   Price Bug), so a "from R$ 999" invented by the store never counts (ADR 0069);
4. **Community signal:** the source post received at least ``min_purchase_comments`` purchase
   comments within ``window_minutes`` of the post (``posted_at``; the Offer's ``observed_at`` when
   the Source gives no post time). Decided when the comments arrive; routing again with
   ``great_deal=True`` gives the Destinations it adds.

A purchase comment contains one of the configured purchase words or phrases ("comprei", "peguei",
"pedido feito") as whole words, accents and case ignored, and not right after a negation in the
same clause: "nao comprei" does not count, "Nao. Comprei sim" does. Each comment counts once.
Nothing here is hardcoded: the targets, the words, and the thresholds come from ``routing.toml``
(ADR 0025).

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from uirasu.domain.anomaly import Observation, clean_baseline, drop_percent, median
from uirasu.domain.classification import OfferClassification, OfferKind
from uirasu.domain.money import Market, Money
from uirasu.domain.offer import Offer, offer_is_product
from uirasu.domain.product_key import ProductKey

__all__ = [
    "CommunitySignalRules",
    "GreatDealPolicy",
    "GreatDealReason",
    "GreatDealVerdict",
    "PriceDropRules",
    "SourceComment",
    "TargetPrice",
]

_WORD_RE = re.compile(r"[a-z0-9]+")
_CLAUSE_BREAK_RE = re.compile(r"[.,;:!?\n]+")
_NEGATIONS = frozenset({"nao", "nem", "nunca"})
_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _words(text: str) -> tuple[str, ...]:
    return tuple(_WORD_RE.findall(_fold(text)))


def _clauses(text: str) -> tuple[tuple[str, ...], ...]:
    """The words of each clause; punctuation ends a clause, so a negation never crosses it."""
    return tuple(_words(part) for part in _CLAUSE_BREAK_RE.split(_fold(text)))


class GreatDealReason(StrEnum):
    """Why an Offer is a Great Deal."""

    TARGET_PRICE = "target_price"
    PRICE_BUG = "price_bug"
    PRICE_DROP = "price_drop"
    COMMUNITY_SIGNAL = "community_signal"


@dataclass(frozen=True, slots=True)
class GreatDealVerdict:
    """The policy's answer: the reason when the Offer is a Great Deal, else ``None``."""

    reason: GreatDealReason | None
    detail: str = ""

    @property
    def is_great_deal(self) -> bool:
        return self.reason is not None


@dataclass(frozen=True, slots=True)
class TargetPrice:
    """A product the owner lists with the price that makes it a Great Deal."""

    id: str
    name: str
    market: Market
    product_keys: frozenset[ProductKey]
    max_price: Money

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _ID_RE.fullmatch(self.id):
            raise ValueError(f"id must be a lowercase identifier, got {self.id!r}.")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string.")
        if not isinstance(self.market, Market):
            raise ValueError("market must be a Market.")
        if isinstance(self.product_keys, ProductKey | str):
            raise ValueError("product_keys must be a collection of ProductKey values.")
        keys = frozenset(self.product_keys)
        if not keys or not all(isinstance(k, ProductKey) for k in keys):
            raise ValueError("product_keys must hold at least one ProductKey.")
        object.__setattr__(self, "product_keys", keys)
        if not isinstance(self.max_price, Money) or not self.max_price.is_positive:
            raise ValueError("max_price must be a positive Money.")
        if self.max_price.currency != self.market.currency:
            raise ValueError(
                f"max_price is in {self.max_price.currency}, market {self.market.country} "
                f"uses {self.market.currency}."
            )

    def reached_by(self, offer: Offer) -> bool:
        """Whether ``offer`` is this product at or below the target, in the same currency."""
        return (
            offer_is_product(offer, self.market, self.product_keys)
            and offer.price.currency == self.max_price.currency
            and offer.price <= self.max_price
        )


@dataclass(frozen=True, slots=True)
class SourceComment:
    """A comment on the source post of an Offer, as the Source reports it."""

    posted_at: datetime
    text: str

    def __post_init__(self) -> None:
        if not isinstance(self.posted_at, datetime) or self.posted_at.tzinfo is None:
            raise ValueError("posted_at must be a timezone-aware datetime.")
        if not isinstance(self.text, str):
            raise ValueError("text must be a string.")


@dataclass(frozen=True, slots=True)
class CommunitySignalRules:
    """How many purchase comments, within how many minutes, make a community signal."""

    purchase_words: tuple[str, ...]
    min_purchase_comments: int
    window_minutes: int
    _phrases: tuple[tuple[str, ...], ...] = field(default=(), init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if isinstance(self.purchase_words, str):
            raise ValueError("purchase_words must be a collection of words, not one string.")
        words = tuple(self.purchase_words)
        phrases = []
        for word in words:
            if not isinstance(word, str) or not _words(word):
                raise ValueError(f"purchase_words has an entry with no letters: {word!r}.")
            phrases.append(_words(word))
        if not phrases:
            raise ValueError("purchase_words must list at least one word.")
        for name in ("min_purchase_comments", "window_minutes"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive int.")
        object.__setattr__(self, "purchase_words", words)
        object.__setattr__(self, "_phrases", tuple(phrases))

    def is_purchase(self, text: str) -> bool:
        """Whether a comment says the person bought, not after a negation in the same clause."""
        for words in _clauses(text):
            for phrase in self._phrases:
                size = len(phrase)
                for start in range(len(words) - size + 1):
                    if words[start : start + size] == phrase and (
                        start == 0 or words[start - 1] not in _NEGATIONS
                    ):
                        return True
        return False

    def purchase_comments(self, posted_at: datetime, comments: Iterable[SourceComment]) -> int:
        """Purchase comments within the window after ``posted_at``."""
        window = timedelta(minutes=self.window_minutes)
        count = 0
        for comment in comments:
            if not isinstance(comment, SourceComment):
                raise TypeError(f"expected SourceComment, got {type(comment).__name__}.")
            elapsed = comment.posted_at - posted_at
            if timedelta(0) <= elapsed <= window and self.is_purchase(comment.text):
                count += 1
        return count


@dataclass(frozen=True, slots=True)
class PriceDropRules:
    """How far below its own history an Offer must be, and how much history it needs (ADR 0069)."""

    min_drop_percent: Decimal
    min_samples: int
    lookback_days: int = 90

    def __post_init__(self) -> None:
        if not isinstance(self.min_drop_percent, Decimal) or not self.min_drop_percent.is_finite():
            raise ValueError("min_drop_percent must be a finite Decimal.")
        if not Decimal(0) < self.min_drop_percent < Decimal(100):
            raise ValueError("min_drop_percent must be between 0 and 100 (exclusive).")
        for name in ("min_samples", "lookback_days"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive int.")

    @property
    def lookback(self) -> timedelta:
        return timedelta(days=self.lookback_days)

    def drop(
        self, offer: Offer, history: Iterable[Observation]
    ) -> tuple[Decimal, Decimal, int] | None:
        """``(drop_percent, median, samples)`` when ``offer`` is a price drop, else ``None``."""
        baseline = clean_baseline(offer, history)
        if len(baseline) < self.min_samples:
            return None  # abstain: too little clean history
        middle = median(baseline)  # positive: every observed price is positive Money
        percent = drop_percent(middle, offer.price.amount)
        if percent < self.min_drop_percent:
            return None
        return percent, middle, len(baseline)


@dataclass(frozen=True, slots=True)
class GreatDealPolicy:
    """Decides whether an Offer is a Great Deal (ADR 0030)."""

    targets: Sequence[TargetPrice]
    community: CommunitySignalRules | None
    price_drop: PriceDropRules | None = None

    def __post_init__(self) -> None:
        targets = tuple(self.targets)
        if not all(isinstance(t, TargetPrice) for t in targets):
            raise ValueError("targets must contain TargetPrice values.")
        ids = [t.id for t in targets]
        if len(set(ids)) != len(ids):
            raise ValueError("target ids must be unique.")
        if self.community is not None and not isinstance(self.community, CommunitySignalRules):
            raise ValueError("community must be CommunitySignalRules or None.")
        if self.price_drop is not None and not isinstance(self.price_drop, PriceDropRules):
            raise ValueError("price_drop must be PriceDropRules or None.")
        object.__setattr__(self, "targets", targets)

    def evaluate(
        self,
        offer: Offer,
        classification: OfferClassification,
        comments: Iterable[SourceComment] = (),
        *,
        posted_at: datetime | None = None,
        history: Iterable[Observation] = (),
    ) -> GreatDealVerdict:
        """The verdict for ``offer``.

        ``comments`` are those of its source post so far, and ``posted_at`` the time of that post;
        without it the window starts at ``offer.observed_at``. ``history`` is the price history the
        price drop reads (observations of other Products, later ones, and price bugs are ignored).
        """
        if not isinstance(offer, Offer):
            raise TypeError(f"expected Offer, got {type(offer).__name__}.")
        if posted_at is not None and (
            not isinstance(posted_at, datetime) or posted_at.tzinfo is None
        ):
            raise ValueError("posted_at must be a timezone-aware datetime or None.")
        if not isinstance(classification, OfferClassification):
            raise TypeError(f"expected OfferClassification, got {type(classification).__name__}.")
        for target in self.targets:
            if target.reached_by(offer):
                return GreatDealVerdict(
                    GreatDealReason.TARGET_PRICE,
                    f"{target.name} at {offer.price} (target {target.max_price})",
                )
        # The kind, never the price mark: a mark gives an Offer no new Destination (ADR 0117).
        if classification.kind is OfferKind.POSSIBLE_PRICE_BUG:
            return GreatDealVerdict(GreatDealReason.PRICE_BUG, "; ".join(classification.reasons))
        if self.price_drop is not None:
            found = self.price_drop.drop(offer, history)
            if found is not None:
                percent, middle, samples = found
                return GreatDealVerdict(
                    GreatDealReason.PRICE_DROP,
                    f"{percent:.1f}% below the median {middle} of {samples} earlier prices",
                )
        if self.community is not None:
            start = offer.observed_at if posted_at is None else posted_at
            count = self.community.purchase_comments(start, comments)
            if count >= self.community.min_purchase_comments:
                return GreatDealVerdict(
                    GreatDealReason.COMMUNITY_SIGNAL,
                    f"{count} purchase comments within {self.community.window_minutes} minutes",
                )
        return GreatDealVerdict(None)
