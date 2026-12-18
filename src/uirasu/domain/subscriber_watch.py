"""Subscriber Watches: watch rules owned by one subscriber (ADR 0068, ADR 0076, issue #202).

A **Subscriber Watch** uses the same ``WatchCriteria`` as an operator's ``WatchRule`` (whole-word
matching, excluded words, price ceiling, Niche and retailer filters), but it has no Destinations:
its only recipient is the subscriber who owns it. The owner is an opaque ``owner`` id issued by
whoever authenticated the request; transport identities (a chat id, a phone number) never enter a
watch, and nothing a subscriber sends can name an editorial channel or another subscriber.

Subscriber input is untrusted, so a ``WatchDraft`` enforces size limits that operator rules do not
need. Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from uirasu.domain.money import Market, Money
from uirasu.domain.offer import Offer
from uirasu.domain.watch import WatchCriteria
from uirasu.domain.watch_template import WatchTemplate

__all__ = [
    "DRAFT_FIELDS",
    "MAX_FILTER_IDS",
    "MAX_NAME_LENGTH",
    "MAX_PHRASES",
    "MAX_PHRASE_LENGTH",
    "SubscriberWatch",
    "SubscriberWatchMatch",
    "WatchDraft",
    "WatchStatus",
    "WatchTargetError",
    "check_owner",
    "check_watch_id",
    "find_subscriber_watch_matches",
]

MAX_NAME_LENGTH = 80
MAX_PHRASES = 10
MAX_PHRASE_LENGTH = 60
MAX_FILTER_IDS = 20

_MAX_RAW_ENTRIES = 100

_OWNER_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_WATCH_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")

DRAFT_FIELDS = frozenset(
    {"name", "required_words", "excluded_words", "max_price", "niches", "retailers"}
)
# Fields that would choose where an alert goes. A subscriber's alert always goes to its owner.
_TARGET_FIELDS = frozenset(
    {
        "channel",
        "chat",
        "chat_id",
        "destination",
        "destinations",
        "group",
        "owner",
        "owner_id",
        "recipient",
        "recipients",
        "user_id",
    }
)


class WatchTargetError(ValueError):
    """A subscriber tried to choose a recipient: a channel, a group, a contact or another owner."""


class WatchStatus(StrEnum):
    """Whether a Subscriber Watch currently matches Offers."""

    ACTIVE = "active"
    PAUSED = "paused"


def check_owner(value: object) -> str:
    """An opaque owner id: lowercase letters, digits, ``_`` and ``-``, up to 64 characters."""
    if not isinstance(value, str) or not _OWNER_RE.fullmatch(value):
        raise ValueError("owner must be an opaque lowercase id of up to 64 characters.")
    return value


def check_watch_id(value: object) -> str:
    """A Subscriber Watch id (assigned by the store)."""
    if not isinstance(value, str) or not _WATCH_ID_RE.fullmatch(value):
        raise ValueError("watch id must be a lowercase id of up to 64 characters.")
    return value


def _check_limited_phrases(values: object, what: str) -> None:
    if isinstance(values, str | bytes) or not isinstance(values, Iterable):
        raise ValueError(f"{what} must be a collection of strings.")
    items = tuple(values)
    if len(items) > MAX_PHRASES:
        raise ValueError(f"{what} accepts at most {MAX_PHRASES} entries.")
    for item in items:
        if isinstance(item, str) and len(item) > MAX_PHRASE_LENGTH:
            raise ValueError(f"{what} entries have at most {MAX_PHRASE_LENGTH} characters.")


def _check_limited_ids(values: Iterable[str], what: str) -> None:
    if len(tuple(values)) > MAX_FILTER_IDS:
        raise ValueError(f"{what} accepts at most {MAX_FILTER_IDS} entries.")


@dataclass(frozen=True, slots=True)
class WatchDraft:
    """What a subscriber may set on a watch: a name and its matching criteria, nothing else."""

    name: str
    criteria: WatchCriteria
    variants: tuple[tuple[str, ...], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string.")
        if len(self.name) > MAX_NAME_LENGTH:
            raise ValueError(f"name has at most {MAX_NAME_LENGTH} characters.")
        if not isinstance(self.criteria, WatchCriteria):
            raise TypeError(f"criteria must be WatchCriteria, got {type(self.criteria).__name__}.")
        if not isinstance(self.variants, tuple) or len(self.variants) > 3:
            raise ValueError("expected up to three variants")
        for words in self.variants:
            if not isinstance(words, tuple):
                raise ValueError("expected variant phrases")
            _check_limited_phrases(words, "variant")
            replace(self.criteria, required_words=words)
        _check_limited_phrases(self.criteria.required_words, "required_words")
        _check_limited_phrases(self.criteria.excluded_words, "excluded_words")
        _check_limited_ids(self.criteria.niches, "niches")
        _check_limited_ids(self.criteria.retailers, "retailers")

    @classmethod
    def from_fields(cls, fields: Mapping[str, object], market: Market) -> WatchDraft:
        """Build a draft from subscriber-supplied fields, refusing any field that picks a target.

        ``max_price`` is an amount in the market currency (``"450.00"``). Unknown fields are
        refused instead of ignored, so a client cannot believe it set something that was dropped.
        """
        if not isinstance(fields, Mapping):
            raise ValueError("fields must be a mapping.")
        targets = sorted(str(key) for key in fields if key in _TARGET_FIELDS)
        if targets:
            raise WatchTargetError(
                f"a subscriber watch is delivered to its owner only; remove {', '.join(targets)}."
            )
        unknown = sorted(str(key) for key in fields if key not in DRAFT_FIELDS)
        if unknown:
            raise ValueError(f"unknown watch fields: {', '.join(unknown)}.")
        if "name" not in fields or "required_words" not in fields:
            raise ValueError("a watch needs a name and required_words.")
        criteria = WatchCriteria(
            market=market,
            required_words=_as_strings(fields["required_words"], "required_words"),
            excluded_words=_as_strings(fields.get("excluded_words", ()), "excluded_words"),
            max_price=_ceiling(fields.get("max_price"), market),
            niches=frozenset(_as_strings(fields.get("niches", ()), "niches")),
            retailers=frozenset(_as_strings(fields.get("retailers", ()), "retailers")),
        )
        name = fields["name"]
        if not isinstance(name, str):
            raise ValueError("name must be a non-empty string.")
        return cls(name=name, criteria=criteria)


def _as_strings(value: object, what: str) -> tuple[str, ...]:
    if isinstance(value, str | bytes) or not isinstance(value, Iterable):
        raise ValueError(f"{what} must be a list of strings.")
    items = tuple(value)
    if len(items) > _MAX_RAW_ENTRIES:  # refuse a flood before tokenizing it
        raise ValueError(f"{what} has too many entries.")
    if not all(isinstance(item, str) for item in items):
        raise ValueError(f"{what} must be a list of strings.")
    return items


def _ceiling(value: object, market: Market) -> Money | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, str | int | Decimal):
        raise ValueError("max_price must be an amount such as '450.00'.")
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation as error:
        raise ValueError("max_price must be an amount such as '450.00'.") from error
    if not amount.is_finite():
        raise ValueError("max_price must be an amount such as '450.00'.")
    ceiling = Money(amount, market.currency)
    try:
        ceiling.quantized()
    except InvalidOperation as error:
        raise ValueError("max_price cannot be displayed in the market currency.") from error
    return ceiling


@dataclass(frozen=True, slots=True)
class SubscriberWatch:
    """A stored watch: its owner, what it looks for, whether it is active, and its revision.

    ``template`` is the owner's alert text (ADR 0077); ``None`` keeps the default alert line.
    """

    id: str
    owner: str
    draft: WatchDraft
    status: WatchStatus
    revision: int
    created_at: datetime
    updated_at: datetime
    template: WatchTemplate | None = None

    def __post_init__(self) -> None:
        check_watch_id(self.id)
        check_owner(self.owner)
        if not isinstance(self.draft, WatchDraft):
            raise TypeError(f"draft must be a WatchDraft, got {type(self.draft).__name__}.")
        object.__setattr__(self, "status", WatchStatus(self.status))
        if isinstance(self.revision, bool) or not isinstance(self.revision, int):
            raise ValueError("revision must be a positive int.")
        if self.revision < 1:
            raise ValueError("revision must be a positive int.")
        for moment in (self.created_at, self.updated_at):
            if not isinstance(moment, datetime) or moment.utcoffset() is None:
                raise ValueError("watch times must be timezone-aware datetimes.")
        if self.template is not None and not isinstance(self.template, WatchTemplate):
            raise TypeError(
                f"template must be a WatchTemplate or None, got {type(self.template).__name__}."
            )

    @property
    def is_active(self) -> bool:
        return self.status is WatchStatus.ACTIVE

    def matches(self, offer: Offer, *, niche: str | None = None) -> bool:
        """Whether this watch is active and ``offer`` meets its criteria."""
        criteria = self.draft.criteria
        return self.is_active and (
            criteria.matches(offer, niche=niche)
            or any(
                replace(criteria, required_words=words).matches(offer, niche=niche)
                for words in self.draft.variants
            )
        )


@dataclass(frozen=True, slots=True)
class SubscriberWatchMatch:
    """An Offer that matched a Subscriber Watch; its only recipient is the watch owner."""

    watch: SubscriberWatch
    offer: Offer

    def __post_init__(self) -> None:
        if not isinstance(self.watch, SubscriberWatch):
            raise TypeError(f"expected SubscriberWatch, got {type(self.watch).__name__}.")
        if not isinstance(self.offer, Offer):
            raise TypeError(f"expected Offer, got {type(self.offer).__name__}.")

    @property
    def recipient(self) -> str:
        """The owner id of the watch: never a channel, a group or another subscriber."""
        return self.watch.owner


def find_subscriber_watch_matches(
    offer: Offer, watches: Iterable[SubscriberWatch], *, niche: str | None = None
) -> tuple[SubscriberWatchMatch, ...]:
    """First matching active watch per recipient for this offer."""
    if not isinstance(offer, Offer):
        raise TypeError(f"expected Offer, got {type(offer).__name__}.")
    matches: dict[str, SubscriberWatchMatch] = {}
    for watch in watches:
        if watch.owner not in matches and watch.matches(offer, niche=niche):
            matches[watch.owner] = SubscriberWatchMatch(watch, offer)
    return tuple(matches.values())
