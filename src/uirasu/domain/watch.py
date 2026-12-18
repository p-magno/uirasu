"""Keyword-based Watch Rules for targeted Offer alerts (ADR 0068).

A **Watch Rule** watches incoming Offers by whole-word / contiguous-phrase matching on the Offer
title (accent- and case-folded), with optional excluded words, maximum price, Niche filter, and
retailer filter. Unlike ``CuratedItem`` (resale margin) or ``TargetPrice`` (exact Product Key), a
Watch Rule works across stores and product variants without knowing each retailer's native ID in
advance.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from uirasu.domain.money import Market, Money
from uirasu.domain.offer import Offer

__all__ = [
    "WatchCriteria",
    "WatchMatch",
    "WatchRule",
    "find_watch_matches",
    "searchable_tokens",
]

_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _tokens(text: str) -> tuple[str, ...]:
    return tuple(_TOKEN_RE.findall(_fold(text)))


def searchable_tokens(text: str) -> tuple[str, ...]:
    """The accent- and case-folded words a watch compares; empty when ``text`` has none."""
    return _tokens(text)


def _contains_phrase(haystack: tuple[str, ...], needle: tuple[str, ...]) -> bool:
    size = len(needle)
    if size == 0 or size > len(haystack):
        return False
    return any(haystack[i : i + size] == needle for i in range(len(haystack) - size + 1))


def _check_identifier(value: object, what: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ValueError(f"{what} must be a lowercase identifier, got {value!r}.")
    return value


def _check_phrases(values: object, what: str, *, allow_empty: bool) -> tuple[tuple[str, ...], ...]:
    if isinstance(values, str | bytes) or not isinstance(values, Iterable):
        raise ValueError(f"{what} must be a collection of strings.")
    raw = tuple(values)
    if not allow_empty and not raw:
        raise ValueError(f"{what} must contain at least one word or phrase.")
    tokenized: list[tuple[str, ...]] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{what} entries must be non-empty strings.")
        parts = _tokens(item)
        if not parts:
            raise ValueError(f"{what} entry {item!r} has no searchable letters or digits.")
        tokenized.append(parts)
    return tuple(tokenized)


def _check_id_set(values: object, what: str) -> frozenset[str]:
    if isinstance(values, str | bytes) or not isinstance(values, Iterable):
        raise ValueError(f"{what} must be a collection of identifiers.")
    items = frozenset(_check_identifier(v, what) for v in values)
    return items


@dataclass(frozen=True, slots=True)
class WatchCriteria:
    """What a watch looks for in an Offer, shared by every kind of watch (ADR 0068, ADR 0076).

    Whole-word / contiguous-phrase matching on the accent- and case-folded title, excluded words,
    an optional price ceiling in the market currency, and optional Niche and retailer filters.
    It carries no Destination: who receives a match is decided by the watch that owns it.
    """

    market: Market
    required_words: tuple[str, ...]
    excluded_words: tuple[str, ...] = ()
    max_price: Money | None = None
    niches: frozenset[str] = frozenset()
    retailers: frozenset[str] = frozenset()
    _required_phrases: tuple[tuple[str, ...], ...] = field(
        default=(), init=False, repr=False, compare=False
    )
    _excluded_phrases: tuple[tuple[str, ...], ...] = field(
        default=(), init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if not isinstance(self.market, Market):
            raise ValueError("market must be a Market.")
        req_phrases = _check_phrases(self.required_words, "required_words", allow_empty=False)
        exc_phrases = _check_phrases(self.excluded_words, "excluded_words", allow_empty=True)
        object.__setattr__(self, "required_words", tuple(self.required_words))
        object.__setattr__(self, "excluded_words", tuple(self.excluded_words))
        object.__setattr__(self, "_required_phrases", req_phrases)
        object.__setattr__(self, "_excluded_phrases", exc_phrases)
        if self.max_price is not None:
            if not isinstance(self.max_price, Money) or not self.max_price.is_positive:
                raise ValueError("max_price must be a positive Money.")
            if self.max_price.currency != self.market.currency:
                raise ValueError(
                    f"max_price is in {self.max_price.currency}, market {self.market.country} "
                    f"uses {self.market.currency}."
                )
        object.__setattr__(self, "niches", _check_id_set(self.niches, "niches"))
        object.__setattr__(self, "retailers", _check_id_set(self.retailers, "retailers"))

    def matches(self, offer: Offer, *, niche: str | None = None) -> bool:
        """Whether ``offer`` satisfies market, filters, price cap, and whole-word rules."""
        if not isinstance(offer, Offer):
            raise TypeError(f"expected Offer, got {type(offer).__name__}.")
        if offer.market != self.market:
            return False
        if self.max_price is not None and (
            offer.price.currency != self.max_price.currency or offer.price > self.max_price
        ):
            return False
        if self.niches and (niche is None or niche not in self.niches):
            return False
        if self.retailers and (offer.store is None or offer.store not in self.retailers):
            return False
        title_tokens = _tokens(offer.title)
        if not all(_contains_phrase(title_tokens, phrase) for phrase in self._required_phrases):
            return False
        return not any(_contains_phrase(title_tokens, phrase) for phrase in self._excluded_phrases)


@dataclass(frozen=True, slots=True)
class WatchRule:
    """An operator's keyword rule targeting one or more Destinations (``watches.toml``)."""

    id: str
    name: str
    market: Market
    required_words: tuple[str, ...]
    destinations: tuple[str, ...]
    excluded_words: tuple[str, ...] = ()
    max_price: Money | None = None
    niches: frozenset[str] = frozenset()
    retailers: frozenset[str] = frozenset()
    _criteria: WatchCriteria = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _check_identifier(self.id, "id")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string.")
        criteria = WatchCriteria(
            market=self.market,
            required_words=self.required_words,
            excluded_words=self.excluded_words,
            max_price=self.max_price,
            niches=self.niches,
            retailers=self.retailers,
        )
        object.__setattr__(self, "required_words", criteria.required_words)
        object.__setattr__(self, "excluded_words", criteria.excluded_words)
        object.__setattr__(self, "niches", criteria.niches)
        object.__setattr__(self, "retailers", criteria.retailers)
        object.__setattr__(self, "_criteria", criteria)
        if isinstance(self.destinations, str | bytes) or not isinstance(
            self.destinations, Iterable
        ):
            raise ValueError("destinations must be a collection of destination ids.")
        dests = tuple(_check_identifier(d, "destinations") for d in self.destinations)
        if not dests:
            raise ValueError("a watch rule needs at least one destination.")
        if len(set(dests)) != len(dests):
            raise ValueError("a watch rule lists a destination twice.")
        object.__setattr__(self, "destinations", dests)

    @property
    def criteria(self) -> WatchCriteria:
        """The matching criteria of this rule, the same type a subscriber watch uses."""
        return self._criteria

    def matches(self, offer: Offer, *, niche: str | None = None) -> bool:
        """Whether ``offer`` satisfies market, filters, price cap, and whole-word rules."""
        return self.criteria.matches(offer, niche=niche)


@dataclass(frozen=True, slots=True)
class WatchMatch:
    """An Offer that matched a configured WatchRule."""

    rule: WatchRule
    offer: Offer

    def __post_init__(self) -> None:
        if not isinstance(self.rule, WatchRule):
            raise TypeError(f"expected WatchRule, got {type(self.rule).__name__}.")
        if not isinstance(self.offer, Offer):
            raise TypeError(f"expected Offer, got {type(self.offer).__name__}.")


def find_watch_matches(
    offer: Offer, rules: Iterable[WatchRule], *, niche: str | None = None
) -> tuple[WatchMatch, ...]:
    """Return every WatchRule that ``offer`` matches, in rule order."""
    if not isinstance(offer, Offer):
        raise TypeError(f"expected Offer, got {type(offer).__name__}.")
    return tuple(WatchMatch(rule, offer) for rule in rules if rule.matches(offer, niche=niche))
