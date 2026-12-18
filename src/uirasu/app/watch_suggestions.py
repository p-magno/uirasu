"""Subscriber-only variant comparison and explicit selection (ADR 0081, 0083)."""

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from types import MappingProxyType

from uirasu.domain.offer import Offer
from uirasu.domain.subscriber_watch import WatchDraft, check_owner
from uirasu.domain.watch import WatchCriteria
from uirasu.domain.watch_evidence import (
    DEFAULT_DISPLAY_DAYS,
    PriceSummary,
    VariantIdentity,
    VariantObservation,
    evaluate_price_drop,
    summarize_variant,
)
from uirasu.ports.price_history import PriceObservation, aware_utc

_DAY = timedelta(days=1)


def _key(words: tuple[str, ...]) -> tuple[str, ...]:
    def normalize(word: str) -> str:
        folded = unicodedata.normalize("NFKD", word.casefold())
        return " ".join(
            re.findall("[a-z0-9]+", "".join(c for c in folded if not unicodedata.combining(c)))
        )

    return tuple(sorted(map(normalize, words)))


@dataclass(frozen=True)
class Alias:
    """Curated complete required phrases, including size and explicit color."""

    words: tuple[str, ...]
    variant: VariantIdentity

    @property
    def key(self) -> tuple[str, ...]:
        return _key(self.words)

    @property
    def shared(self) -> tuple[str, ...] | None:
        """Only a single explicit color phrase may change inside the required words."""
        if not self.variant.color:
            return None
        color = _key((self.variant.color,))[0]
        if not color:
            return None
        pattern = re.compile(r"(?<!\w)" + re.escape(color) + r"(?!\w)")
        parts = [pattern.subn("#", word) for word in self.key]
        if sum(count for _, count in parts) != 1:
            return None
        return tuple(sorted(word for word, _ in parts))


@dataclass(frozen=True)
class Publication:
    """Verified attribution only. A campaign id stays stable across reposts."""

    offer: Offer
    campaign: str
    niche: str | None = None
    exclude_from_baseline: bool = False

    def observation(self, variant: VariantIdentity) -> VariantObservation:
        offer = self.offer
        if not self.campaign.strip() or offer.market != variant.market:
            raise ValueError("missing campaign or mismatched market")
        return VariantObservation(
            variant,
            PriceObservation(
                offer.product_key,
                offer.price,
                offer.observed_at,
                offer.source,
                self.exclude_from_baseline,
            ),
        )


@dataclass(frozen=True)
class Aggregate:
    summary: PriceSummary
    covered: frozenset[int]
    promotions: tuple[tuple[int, datetime], ...]


def _aggregate(
    alias: Alias, criteria: WatchCriteria, rows: Iterable[Publication], end: datetime
) -> Aggregate:
    # Keep regular prices above the ceiling in coverage and the independent baseline.
    filtered = replace(criteria, required_words=alias.words, max_price=None)
    attributed = [
        (row, row.observation(alias.variant)) for row in rows if not row.exclude_from_baseline
    ]
    history = [item for _, item in attributed]
    entries = [
        (row, item) for row, item in attributed if filtered.matches(row.offer, niche=row.niche)
    ]
    summary = summarize_variant(alias.variant, (item for _, item in entries), as_of=end)
    if not summary.has_evidence:
        return Aggregate(summary, frozenset(), ())
    covered = set()
    last = {}
    promotions = {}
    seen = set()
    for row, item in sorted(
        entries, key=lambda pair: (pair[0].offer.observed_at, pair[0].offer.price.amount)
    ):
        moment = row.offer.observed_at.astimezone(UTC)
        if moment > end:
            break
        slot = min((end - moment) // _DAY, DEFAULT_DISPLAY_DAYS - 1)
        if moment >= summary.window_start:
            listing = row.offer.product_key, row.offer.source
            if last.get(listing) == row.offer.price:
                continue
            last[listing] = row.offer.price
            covered.add(slot)
        if row.campaign in seen:
            continue
        if moment < summary.window_start or (
            criteria.max_price and row.offer.price > criteria.max_price
        ):
            continue
        if evaluate_price_drop(item, history):
            # Only a counted promotion consumes its campaign: an earlier sighting outside the
            # window, above the ceiling or at full price must not hide it.
            seen.add(row.campaign)
            promotions[slot] = moment
    return Aggregate(summary, frozenset(covered), tuple(promotions.items()))


@dataclass(frozen=True)
class Snapshot:
    criteria: WatchCriteria
    as_of: datetime
    checkpoint: int
    aggregates: Mapping[Alias, Aggregate]


def refresh(
    criteria: WatchCriteria,
    changes: Mapping[Alias, Iterable[Publication]],
    *,
    as_of: datetime,
    checkpoint: int,
    previous: Snapshot | None = None,
) -> Snapshot:
    """Atomically replace affected alias histories. Supply all aliases on window rollover."""
    end = aware_utc(as_of, "as_of")
    data = {}
    if previous:
        if (
            previous.criteria != criteria
            or end < previous.as_of
            or checkpoint < previous.checkpoint
        ):
            raise ValueError("invalid checkpoint or filters")
        if end == previous.as_of:
            if checkpoint == previous.checkpoint:
                return previous
            data.update(previous.aggregates)
        elif not previous.aggregates.keys() <= changes.keys():
            raise ValueError("incomplete window refresh")
    for alias, rows in changes.items():
        data[alias] = _aggregate(alias, criteria, rows, end)
    return Snapshot(criteria, end, checkpoint, MappingProxyType(data))


@dataclass(frozen=True)
class Option:
    words: tuple[str, ...]
    summary: PriceSummary
    common_days: int
    promotion_days: int
    original_days: int
    latest: datetime


@dataclass(frozen=True)
class Selection:
    owner: str
    original: WatchDraft
    draft: WatchDraft

    def apply(self, owner: str, draft: WatchDraft) -> WatchDraft:
        if owner != self.owner or draft != self.original:
            raise ValueError("selection belongs to another owner or draft")
        return self.draft


@dataclass(frozen=True)
class Preview:
    owner: str
    draft: WatchDraft
    revision: int
    original: Alias | None = None
    summary: PriceSummary | None = None
    options: tuple[Option, ...] = ()
    reason: str | None = None

    def accept(
        self, owner: str, draft: WatchDraft, revision: int, *, choices: Sequence[int]
    ) -> Selection:
        if (owner, draft, revision) != (self.owner, self.draft, self.revision):
            raise ValueError("foreign or stale preview")
        if any(type(i) is not int or not 1 <= i <= len(self.options) for i in choices):
            raise ValueError("unknown suggestion")
        variants = tuple(self.options[i - 1].words for i in sorted(set(choices)))
        return Selection(owner, draft, replace(draft, variants=variants))


def _compare(original: Aggregate, alias: Alias, other: Aggregate) -> Option | None:
    common = original.covered & other.covered
    dates = [moment for slot, moment in other.promotions if slot in common]
    baseline = sum(slot in common for slot, _ in original.promotions)
    if len(common) < 14 or len(dates) < 3 or len(dates) <= baseline:
        return None
    return Option(alias.words, other.summary, len(common), len(dates), baseline, max(dates))


def suggest(
    owner: str,
    draft: WatchDraft,
    revision: int,
    aliases: Sequence[Alias],
    snapshot: Snapshot | None,
    *,
    as_of: datetime,
) -> Preview:
    """Resolve complete editable phrases only. Never guess attributes from a listing id."""
    preview = Preview(check_owner(owner), draft, revision)
    criteria = draft.criteria
    catalog = {}
    for alias in aliases:
        if alias.variant.market == criteria.market:
            catalog.setdefault(alias.key, set()).add(alias.variant)
    key = _key(criteria.required_words)
    matches = [a for a in aliases if a.variant.market == criteria.market and a.key == key]
    if not matches or len(catalog[matches[0].key]) != 1 or matches[0].shared is None:
        return replace(preview, reason="clarify")
    original = matches[0]
    preview = replace(preview, original=original)
    if snapshot is None or snapshot.criteria != criteria or original not in snapshot.aggregates:
        return replace(preview, reason="unavailable")
    if not timedelta() <= aware_utc(as_of, "as_of") - snapshot.as_of < _DAY:
        return replace(preview, reason="stale")
    base = snapshot.aggregates[original]
    options = {}
    for alias in aliases:
        variant = alias.variant
        if (
            not variant.color
            or alias.shared != original.shared
            or variant == original.variant
            or replace(variant, color=original.variant.color) != original.variant
            or len(catalog[alias.key]) != 1
            or alias not in snapshot.aggregates
        ):
            continue
        option = _compare(base, alias, snapshot.aggregates[alias])
        if option:
            options.setdefault(variant, option)
    ranked = sorted(
        options.values(), key=lambda o: (-o.promotion_days, -o.latest.timestamp(), o.words)
    )
    return replace(
        preview,
        summary=base.summary,
        options=tuple(ranked[:3]),
        reason=None if ranked else "insufficient",
    )
