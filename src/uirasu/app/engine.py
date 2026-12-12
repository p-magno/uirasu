"""The Engine: one Source event in, alerts out (ADR 0008, ADR 0030, ADR 0033).

``Engine.handle(event)`` runs the pipeline for one Source event:

- **New post:** normalize the raw Offer; store it once per post (a replay stops here); drop a
  duplicate Offer inside the dedup window (in memory, or in SQLite to survive restarts); record
  its Discovered Product and price in the price history, when one is given (a Possible Price Bug
  is flagged so it never enters a baseline); classify it (the reference price is the expected resale
  price of a matching Curated Item); assign its Niche; evaluate its seller; find Resale
  Opportunities (a ``caution`` seller suppresses them, ADR 0005); decide whether it is a Great Deal
  (target price or price bug); route every alert; build each link with ``publishable_link`` (never
  affiliated for a personal Destination); format; publish; record each publication.
- **New comments:** add them to the post's comments; when they make the Offer a Great Deal (the
  community signal), route again and publish only to the Destinations it adds.

Publishing and editing retry transient network failures (``RetryPolicy``, #57). Delivery is at
least once: a timeout after the Destination received a message can make a retry publish it twice,
while an edit is safe to repeat. When retries run out, the post stays stored with the publications
it got; handling the same post again publishes only what is missing.
``add_details(source, post_id, details, ended=False)`` is Phase 2: it renders the whole message of
every publication of the post again and edits it (ADR 0036). ``notes`` keeps a line for each
decision that published nothing (replays, duplicates, suppressed resale alerts).

What a post needs after it was handled (its seller data, its comments, the alert behind each
publication) is kept in memory here; the resilient runner (#57) persists it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from uirasu.app.retry import RetryPolicy
from uirasu.config.loader import UirasuConfig
from uirasu.domain.anomaly import AnomalyRules, PriceAnomaly, detect_anomaly
from uirasu.domain.classification import OfferClassification, classify_offer
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR, Market
from uirasu.domain.offer import Deduplicator, Offer, OfferError, OfferNormalizer, offer_is_product
from uirasu.domain.resale import ResaleOpportunity, find_resale_opportunities
from uirasu.domain.routing import AlertKind, Destination
from uirasu.domain.seller import SellerInfo, SellerReliability, evaluate_seller
from uirasu.formatting.formatter import Formatter
from uirasu.ports.affiliator import Affiliator, publishable_link
from uirasu.ports.offer_repository import OfferRepository, Publication
from uirasu.ports.price_history import PriceHistoryRepository, PriceObservation
from uirasu.ports.publisher import Publisher
from uirasu.ports.source import NewComments, SourceEvent, SourcePost

__all__ = ["Engine", "MalformedPostError"]


class MalformedPostError(ValueError):
    """A post's raw Offer could not be normalized: bad data from the Source, not a bug."""


DEFAULT_DEDUP_WINDOW = timedelta(hours=6)
_PRUNE_EVERY = 500


class OfferDeduplicator(Protocol):
    """The domain ``Deduplicator`` or its SQLite twin."""

    def admit(self, offer: Offer) -> bool: ...

    def prune(self, now: datetime) -> int: ...


@dataclass(frozen=True, slots=True)
class _Decision:
    classification: OfferClassification
    niche: str
    seller: SellerReliability
    alerts: tuple[tuple[AlertKind, ResaleOpportunity | PriceAnomaly | None], ...]
    suppressed_anomaly: PriceAnomaly | None = None


@dataclass(frozen=True, slots=True)
class _Rendered:
    destination: Destination
    kind: AlertKind
    found: ResaleOpportunity | PriceAnomaly | None


@dataclass
class Engine:
    """Composes the domain and the ports for one market."""

    config: UirasuConfig
    publishers: Mapping[str, Publisher]
    offers: OfferRepository
    market: Market = MARKET_BR
    affiliator: Affiliator | None = None
    formatter: Formatter = field(default_factory=Formatter)
    dedup_window: timedelta = DEFAULT_DEDUP_WINDOW
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    price_history: PriceHistoryRepository | None = None
    dedup: OfferDeduplicator | None = None
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    notes: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._router = self.config.router()
        self._rules = self.config.price_bug_rules()
        self._niches = self.config.niche_classifier()
        self._curated = self.config.curated_items_for_radar()
        self._policy = self.config.great_deal_policy()
        anomaly = self.config.anomaly
        self._anomaly_rules: AnomalyRules | None = None if anomaly is None else anomaly.to_rules()
        self._lookback = timedelta(days=90 if anomaly is None else anomaly.lookback_days)
        self._normalizer = OfferNormalizer(self.market)
        self._dedup: OfferDeduplicator = (
            Deduplicator(window=self.dedup_window) if self.dedup is None else self.dedup
        )
        self._sellers: dict[tuple[str, str], SellerInfo | None] = {}
        self._comments: dict[tuple[str, str], list[SourceComment]] = {}
        # By (Publisher, publication id): two Publishers may hand out the same ids.
        self._rendered: dict[tuple[str, str], _Rendered] = {}
        self._posts_seen = 0
        for destination in self._router.destinations:
            if destination.publisher not in self.publishers:
                raise ValueError(
                    f"destination {destination.id!r} needs Publisher {destination.publisher!r}, "
                    f"which is not loaded."
                )

    async def handle(self, event: SourceEvent) -> None:
        """Run the pipeline for one Source event."""
        if isinstance(event, SourcePost):
            await self._on_post(event)
        elif isinstance(event, NewComments):
            await self._on_comments(event)
        else:
            raise TypeError(f"expected a Source event, got {type(event).__name__}.")

    def _decide(self, offer: Offer, seller_info: SellerInfo | None) -> _Decision:
        reference = next(
            (
                item.expected_resale_price
                for item in self._curated
                if offer_is_product(offer, item.market, item.product_keys)
            ),
            None,
        )
        classification = classify_offer(offer, self._rules, reference=reference)
        seller = evaluate_seller(seller_info, self.config.sellers.thresholds_for(offer.store))
        alerts: list[tuple[AlertKind, ResaleOpportunity | PriceAnomaly | None]] = []
        for opportunity in find_resale_opportunities(offer, self._curated, seller):
            if opportunity.automatic_alert:
                alerts.append((AlertKind.RESALE_OPPORTUNITY, opportunity))
        suppressed = None
        # Not curated: the historical half of the radar (ADR 0004). A Possible Price Bug is left
        # to its own alert, which carries the cancellation warning.
        if reference is None and not classification.is_possible_price_bug:
            anomaly = self._anomaly(offer, seller)
            if anomaly is not None and anomaly.automatic_alert:
                alerts.append((AlertKind.RESALE_OPPORTUNITY, anomaly))
            elif anomaly is not None:
                suppressed = anomaly
        alerts.append((AlertKind(classification.kind.value), None))
        return _Decision(
            classification=classification,
            niche=self._niches.classify(offer.title).niche,
            seller=seller,
            alerts=tuple(alerts),
            suppressed_anomaly=suppressed,
        )

    def _anomaly(self, offer: Offer, seller: SellerReliability) -> PriceAnomaly | None:
        if self._anomaly_rules is None or self.price_history is None:
            return None
        history = self.price_history.clean_observations(
            offer.product_key, offer.price.currency, since=offer.observed_at - self._lookback
        )
        return detect_anomaly(offer, history, self._anomaly_rules, seller)

    async def _on_post(self, event: SourcePost) -> None:
        try:
            offer = self._normalizer.normalize(event.offer)
        except OfferError as error:
            raise MalformedPostError(str(error)) from error
        self._posts_seen += 1
        if self._posts_seen % _PRUNE_EVERY == 0:
            self._dedup.prune(self.clock())  # expired admissions never pile up
        replay = not self.offers.save(event.source, event.post_id, event.posted_at, offer)
        stored = self.offers.get(event.source, event.post_id)
        if replay and stored is not None and stored.admitted:
            # A replay of an admitted post (this run, or before a restart with SQLite): finish
            # what a failure left out, never more.
            await self._admitted(event, offer, finishing=len(stored.publications))
            return
        if not self._dedup.admit(offer):
            reason = "replayed post" if replay else "duplicate offer"
            self.notes.append(f"{event.source}/{event.post_id}: {reason}, skipped")
            return
        self.offers.mark_admitted(event.source, event.post_id)
        await self._admitted(event, offer, finishing=None)

    async def _admitted(self, event: SourcePost, offer: Offer, *, finishing: int | None) -> None:
        """Record, decide, and publish an admitted post; ``finishing`` = publications it had."""
        key = (event.source, event.post_id)
        self._sellers[key] = event.seller
        self._comments.setdefault(key, [])
        decision = self._decide(offer, event.seller)
        self._record_price(offer, decision.classification)  # idempotent on a replay
        if finishing is None:
            for name in (
                o.item.name
                for o in find_resale_opportunities(offer, self._curated, decision.seller)
                if not o.automatic_alert
            ):
                self.notes.append(
                    f"{event.source}/{event.post_id}: resale opportunity for {name} not alerted "
                    "(caution seller)"
                )
            if decision.suppressed_anomaly is not None:
                self.notes.append(
                    f"{event.source}/{event.post_id}: price anomaly not alerted (caution seller)"
                )
        verdict = self._policy.evaluate(
            offer, decision.classification, self._comments[key], posted_at=event.posted_at
        )
        await self._publish(event.source, event.post_id, offer, decision, verdict.is_great_deal)
        if finishing is not None:
            stored = self.offers.get(event.source, event.post_id)
            done = stored is not None and len(stored.publications) > finishing
            outcome = "missing publications done" if done else "skipped"
            self.notes.append(f"{event.source}/{event.post_id}: replayed post, {outcome}")

    def _record_price(self, offer: Offer, classification: OfferClassification) -> None:
        """Register the Discovered Product and its price (a price bug never enters a baseline)."""
        if self.price_history is None:
            return
        self.price_history.upsert_product(
            offer.product_key, offer.title, offer.market, offer.observed_at
        )
        self.price_history.record(
            PriceObservation(
                offer.product_key,
                offer.price,
                offer.observed_at,
                offer.source,
                exclude_from_baseline=classification.exclude_from_baseline,
            )
        )

    async def _on_comments(self, event: NewComments) -> None:
        key = (event.source, event.post_id)
        stored = self.offers.get(event.source, event.post_id)
        if stored is None:
            self.notes.append(f"{event.source}/{event.post_id}: comments on an unknown post")
            return
        if key not in self._comments:
            self.notes.append(f"{event.source}/{event.post_id}: comments on a skipped post")
            return
        self._comments[key].extend(event.comments)
        decision = self._decide(stored.offer, self._sellers[key])
        verdict = self._policy.evaluate(
            stored.offer, decision.classification, self._comments[key], posted_at=stored.posted_at
        )
        if verdict.is_great_deal:
            await self._publish(event.source, event.post_id, stored.offer, decision, True)

    async def _publish(
        self, source: str, post_id: str, offer: Offer, decision: _Decision, great_deal: bool
    ) -> None:
        stored = self.offers.get(source, post_id)
        served = set() if stored is None else set(stored.destination_ids)
        if offer.url is None:
            self.notes.append(f"{source}/{post_id}: no link to publish")
            return
        for kind, found in decision.alerts:
            for destination in self._router.route(
                market=offer.market,
                niche=decision.niche,
                kind=kind,
                source=source,
                great_deal=great_deal,
            ):
                if destination.id in served:
                    continue
                link = await publishable_link(destination, offer.url, self.affiliator)
                message = self.formatter.alert(
                    offer,
                    kind=kind,
                    link=link,
                    seller=decision.seller,
                    niche=decision.niche,
                    resale=found if isinstance(found, ResaleOpportunity) else None,
                    anomaly=found if isinstance(found, PriceAnomaly) else None,
                    price_bug=decision.classification.is_possible_price_bug,
                )
                publisher = self.publishers[destination.publisher]
                publication_id = await self.retry.call(
                    lambda: publisher.publish(destination, message),  # noqa: B023 - awaited at once
                    what=f"publish to {destination.id}",
                )
                self.offers.add_publication(
                    source, post_id, Publication(destination.id, publication_id, self.clock())
                )
                self._rendered[(destination.publisher, publication_id)] = _Rendered(
                    destination, kind, found
                )
                served.add(destination.id)

    async def add_details(
        self, source: str, post_id: str, details: Sequence[str] = (), *, ended: bool = False
    ) -> int:
        """Phase 2: edit every publication of a post with the whole new message; how many."""
        stored = self.offers.get(source, post_id)
        if stored is None:
            raise LookupError(f"post {post_id!r} of {source!r} was never handled.")
        decision = self._decide(stored.offer, self._sellers.get((source, post_id)))
        edited = 0
        destinations = {d.id: d for d in self._router.destinations}
        for publication in stored.publications:
            publisher_name = destinations[publication.destination_id].publisher
            rendered = self._rendered[(publisher_name, publication.publication_id)]
            link = await publishable_link(rendered.destination, stored.offer.url, self.affiliator)  # type: ignore[arg-type]
            message = self.formatter.alert(
                stored.offer,
                kind=rendered.kind,
                link=link,
                seller=decision.seller,
                niche=decision.niche,
                resale=rendered.found if isinstance(rendered.found, ResaleOpportunity) else None,
                anomaly=rendered.found if isinstance(rendered.found, PriceAnomaly) else None,
                price_bug=decision.classification.is_possible_price_bug,
                details=details,
                ended=ended,
            )
            publisher = self.publishers[rendered.destination.publisher]
            await self.retry.call(
                lambda: publisher.edit(publication.publication_id, message),  # noqa: B023
                what=f"edit {publication.publication_id}",
            )
            edited += 1
        return edited
