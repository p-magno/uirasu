"""The Engine: one Source event in, alerts out (ADR 0008, ADR 0030, ADR 0033).

``Engine.handle(event)`` runs the pipeline for one Source event:

- **New post:** normalize the raw Offer; store it once per post (a replay stops here); drop a
  duplicate Offer inside the dedup window (in memory, or in SQLite to survive restarts); record
  its Discovered Product and price in the price history, when one is given (a Possible Price Bug
  is flagged so it never enters a baseline); classify it (the reference price is the expected resale
  price of a matching Curated Item, and the usual price is read from the history when
  ``[price_bug.history]`` is on, and only until the post has a message, ADR 0118); assign its Niche;
  evaluate its seller; find Resale Opportunities (a ``caution`` seller suppresses them, ADR 0005);
  decide whether it is a Great Deal (target price or price bug); route every alert; build each link
  with ``publishable_link`` (never affiliated for a personal Destination); format; publish; record
  each publication. An Offer of a Single-Channel Store reaches one third-party channel only
  (ADR 0063).
- **Personal only (ADR 0111):** an Offer whose title the Source marked as doubtful goes through the
  same steps but reaches only the owner's personal Destinations: never a channel, a subscriber or
  the enrichment model. When the same product and price then comes with a good title, that one is
  still published, and the owner's message is taken over instead of sent twice.
- **Unchecked post (ADR 0116):** a post whose store link was not opened is compared with the
  subscribers' own price alerts and nothing else. It is not stored, deduplicated, priced, routed or
  enriched, so nothing that reads those ever sees it.
- **New comments:** add them to the post's comments; when they make the Offer a Great Deal (the
  community signal), route again and publish only to the Destinations it adds.

Publishing and editing retry transient network failures (``RetryPolicy``, #57). Delivery is at
least once: a timeout after the Destination received a message can make a retry publish it twice,
while an edit is safe to repeat. When retries run out, the post stays stored with the publications
it got; handling the same post again publishes only what is missing.
``add_details(source, post_id, details, ended=False)`` is Phase 2: it renders the whole message of
every publication of the post again and edits it (ADR 0036). Each decision that published nothing
(replays, duplicates, suppressed resale alerts) becomes a note: it is logged (``uirasu.engine``,
info, the text in the ``note`` field), so it reaches the runner's JSON logs, and ``notes`` keeps
the latest ``MAX_NOTES`` of them for the demo and the tests.

What a post needs after it was handled (its seller data, its comments, the alert each publication
carried) is stored in the ``OfferRepository`` (ADR 0038), never only in memory, so with SQLite it
survives a restart: comments that arrive afterwards still count for the community signal, and a
Phase 2 edit still renders each publication's alert.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Protocol, TypeVar
from weakref import WeakValueDictionary

from uirasu.adapters.memory_coupon_repository import InMemoryCouponRepository
from uirasu.app.delivery import DeliveryQueues
from uirasu.app.retry import RetryPolicy
from uirasu.app.subscriber_delivery import SubscriberDelivery, is_subscriber_receipt
from uirasu.app.telemetry import NoopTelemetry, TelemetryPort, trace
from uirasu.app.watch_evidence import WatchEvidenceService
from uirasu.config.loader import UirasuConfig
from uirasu.domain.anomaly import AnomalyRules, PriceAnomaly, detect_anomaly, drop_percent
from uirasu.domain.classification import (
    OfferClassification,
    OfferKind,
    Perk,
    classify_offer,
    classify_perk,
)
from uirasu.domain.coupon import (
    Coupon,
    coupon_page,
    ended_codes,
    parse_coupons,
    says_ended,
)
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR, Market
from uirasu.domain.niche import UNCATEGORIZED, NicheAssignment, fill_uncategorized
from uirasu.domain.offer import Deduplicator, Offer, OfferError, OfferNormalizer, offer_is_product
from uirasu.domain.resale import ResaleOpportunity, find_resale_opportunities
from uirasu.domain.routing import AlertKind, Destination
from uirasu.domain.seller import SellerInfo, SellerReliability, evaluate_seller
from uirasu.domain.shopper_action import shopper_action
from uirasu.domain.url import CanonicalUrl, canonicalize
from uirasu.domain.watch import WatchMatch, find_watch_matches
from uirasu.domain.watch_evidence import VariantIdentity, VariantObservation
from uirasu.formatting.formatter import Formatter
from uirasu.formatting.watch_evidence import format_watch_evidence
from uirasu.ports.affiliator import Affiliator, publishable_link
from uirasu.ports.coupon_repository import CouponRepository, StoredCoupon
from uirasu.ports.feature_flags import FLAG_COUPONS, FeatureFlagPort
from uirasu.ports.offer_repository import (
    OfferRepository,
    Publication,
    PublishedAlert,
    StoredOffer,
)
from uirasu.ports.price_history import PriceHistoryRepository, PriceObservation
from uirasu.ports.publisher import (
    AlertMessage,
    MessageRejectedError,
    PublicationNotFoundError,
    Publisher,
    link_fits,
)
from uirasu.ports.source import NewComments, PostText, SourceEvent, SourcePost, UncheckedPost

T = TypeVar("T")
__all__ = ["Engine", "MalformedPostError"]


if TYPE_CHECKING:
    from uirasu.enrichment.dispatcher import Dispatcher


class MalformedPostError(ValueError):
    """A post's raw Offer could not be normalized: bad data from the Source, not a bug."""


DEFAULT_DEDUP_WINDOW = timedelta(hours=6)
MAX_NOTES = 1000
_log = logging.getLogger("uirasu.engine")
_PRUNE_EVERY = 500


class OfferDeduplicator(Protocol):
    """The domain ``Deduplicator`` or its SQLite twin."""

    def admit(self, offer: Offer) -> bool: ...

    def prune(self, now: datetime) -> int: ...


@dataclass(frozen=True, slots=True)
class _Decision:
    classification: OfferClassification
    unstored: OfferClassification  # the one to use when a price mark found now cannot be stored
    niche: str
    also: str | None  # the second niche of a combo (ADR 0094)
    seller: SellerReliability
    alerts: tuple[tuple[AlertKind, Found], ...]
    watch_matches: tuple[WatchMatch, ...] = ()
    suppressed_anomaly: PriceAnomaly | None = None
    twins: tuple[StoredOffer, ...] = ()  # the same deal, already sent to the owner (ADR 0111)
    # What the usual price read, long enough for every rule; ``None``: not read (ADR 0118).
    shared: tuple[PriceObservation, ...] | None = None


Found = ResaleOpportunity | PriceAnomaly | WatchMatch | None


def _published_alert(kind: AlertKind, found: Found) -> PublishedAlert:
    """What a publication carries, so a Phase 2 edit can render it again (ADR 0038)."""
    if isinstance(found, ResaleOpportunity):
        return PublishedAlert(kind, curated_item_id=found.item.id)
    if isinstance(found, PriceAnomaly):
        return PublishedAlert(kind, anomaly_median=found.median, anomaly_samples=found.samples)
    if isinstance(found, WatchMatch):
        return PublishedAlert(kind, watch_rule_id=found.rule.id)
    return PublishedAlert(kind)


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
    coupons: CouponRepository = field(default_factory=InMemoryCouponRepository)
    feature_flags: FeatureFlagPort | None = None
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    notes: list[str] = field(default_factory=list)

    delivery: DeliveryQueues | None = None
    subscribers: SubscriberDelivery | None = None
    dispatcher: Dispatcher | None = None
    telemetry: TelemetryPort = field(default_factory=NoopTelemetry)

    async def _send(
        self, destination: Destination, operation: Callable[[], Awaitable[T]], *, what: str
    ) -> T:
        if self.delivery is None:
            return await self.retry.call(operation, what=what)
        return await self.delivery.call(destination, operation, self.retry)

    def __post_init__(self) -> None:
        self._publishing: WeakValueDictionary[tuple[str, str], asyncio.Lock] = WeakValueDictionary()
        self._router = self.config.router()
        # An Affiliator may require something of the Destinations (ADR 0095): fail at load.
        check = getattr(self.affiliator, "check_destinations", None)
        if check is not None:
            check(self._router.destinations)
        if self.subscribers is not None:
            if self.delivery is None:
                raise ValueError("Subscriber delivery requires shared queues")
            targets = {d.target.strip() for d in self._router.destinations}
            self.subscribers.reserved = frozenset(targets)
            if any(is_subscriber_receipt(d.id) for d in self._router.destinations) or any(
                d.target.strip() in targets for d in self.subscribers.recipients.values()
            ):
                raise ValueError("Subscriber and operator destinations must be separate")
        self._rules = self.config.price_bug_rules()
        self._niches = self.config.niche_classifier()
        self._niche_ids = frozenset(n.id for n in self._niches.niches)
        self._curated = self.config.curated_items_for_radar()
        self._watches = self.config.watch_rules()
        self._policy = self.config.great_deal_policy()
        anomaly = self.config.anomaly
        self._anomaly_rules: AnomalyRules | None = None if anomaly is None else anomaly.to_rules()
        self._lookback = None if anomaly is None else timedelta(days=anomaly.lookback_days)
        self._normalizer = OfferNormalizer(self.market)
        self._dedup: OfferDeduplicator = (
            Deduplicator(window=self.dedup_window) if self.dedup is None else self.dedup
        )
        self._coupon_locks: WeakValueDictionary[tuple[str, str], asyncio.Lock] = (
            WeakValueDictionary()
        )
        self._posts_seen = 0
        # Perks published this run, by canonical link (a Perk is not stored as an Offer).
        self._perks_published: dict[str, datetime] = {}
        for section, rules in (
            ("great_deals.price_drop", self._policy.price_drop),
            ("price_bug.history", self._rules.history),
        ):
            if rules is not None and self.price_history is None:
                raise ValueError(
                    f"[{section}] reads the price history: give the Engine a "
                    "price_history (a SQLite state file)."
                )
        for destination in self._router.destinations:
            if destination.publisher not in self.publishers:
                raise ValueError(
                    f"destination {destination.id!r} needs Publisher {destination.publisher!r}, "
                    f"which is not loaded."
                )

    def _note(self, text: str) -> None:
        """Log a decision that published nothing and keep the latest ``MAX_NOTES`` of them."""
        _log.info("engine note", extra={"note": text})
        self.notes.append(text)
        if len(self.notes) > MAX_NOTES:
            del self.notes[: len(self.notes) - MAX_NOTES]

    async def handle(self, event: SourceEvent) -> None:
        """Run the pipeline for one Source event."""
        if isinstance(event, SourcePost):
            with trace("offer", telemetry=self.telemetry):
                await self._on_post(event)
        elif isinstance(event, NewComments):
            await self._on_comments(event)
        elif isinstance(event, PostText):
            await self._on_text(event)
        elif isinstance(event, UncheckedPost):
            self._on_unchecked(event)
        else:
            raise TypeError(f"expected a Source event, got {type(event).__name__}.")

    def _decide(
        self,
        offer: Offer,
        seller_info: SellerInfo | None,
        sent: int | None = None,
        *,
        editing: bool = False,
    ) -> _Decision:
        """Judge ``offer``. ``sent``: the messages its post already has, ``None`` the first time."""
        twins = self._find_twins(offer)
        reference = next(
            (
                item.expected_resale_price
                for item in self._curated
                if offer_is_product(offer, item.market, item.product_keys)
            ),
            None,
        )
        # The text and the reference decide the kind, with no history. Only a Promotion can still
        # get the warning from its usual price, and what a message of the post said stands: it is
        # compared again only when that cannot be read (ADR 0118).
        classification = classify_offer(offer, self._rules, reference=reference)
        promotion = classification.kind is OfferKind.PROMOTION
        radar = reference is None and promotion
        shared = None
        judged = promotion and sent is not None
        marked = self._was_marked(offer, editing=editing) if judged else False
        if marked:
            classification = replace(classification, marked_by_price=True)
        elif promotion and (not sent or marked is None):
            shared = self._read_ahead(offer, twins, radar=radar)
        unstored = classification
        if shared:
            classification = classify_offer(offer, self._rules, reference=reference, history=shared)
        seller = evaluate_seller(seller_info, self.config.sellers.thresholds_for(offer.store))
        alerts: list[tuple[AlertKind, Found]] = []
        for opportunity in find_resale_opportunities(offer, self._curated, seller):
            if opportunity.automatic_alert:
                alerts.append((AlertKind.RESALE_OPPORTUNITY, opportunity))
        suppressed = None
        # Not curated: the historical half of the radar (ADR 0004). A Possible Price Bug is left
        # to its own alert, which carries the warning; a Promotion with a price mark has no other
        # alert, so the radar keeps running for it (ADR 0117).
        if radar:
            anomaly = self._anomaly(offer, seller, twins, shared)
            if anomaly is not None and anomaly.automatic_alert:
                alerts.append((AlertKind.RESALE_OPPORTUNITY, anomaly))
            elif anomaly is not None:
                suppressed = anomaly
        alerts.append((AlertKind(classification.kind.value), None))
        assigned = self._assign_niche(offer)
        niche = assigned.niche
        watch_matches = find_watch_matches(offer, self._watches, niche=niche)
        return _Decision(
            classification=classification,
            unstored=unstored,
            niche=niche,
            also=assigned.also,
            seller=seller,
            alerts=tuple(alerts),
            watch_matches=watch_matches,
            suppressed_anomaly=suppressed,
            twins=twins,
            shared=shared,
        )

    def _assign_niche(self, offer: Offer) -> NicheAssignment:
        assigned = self._niches.classify(offer.title)
        if assigned.is_uncategorized and offer.suggested_niche is not None:
            assigned = fill_uncategorized(assigned, offer.suggested_niche, self._niche_ids)
            if assigned.is_uncategorized:
                _log.warning(
                    "suggested niche is not in the taxonomy, ignored",
                    extra={"source": offer.source, "suggested_niche": offer.suggested_niche},
                )
        return assigned

    def _anomaly(
        self,
        offer: Offer,
        seller: SellerReliability,
        twins: Sequence[StoredOffer],
        shared: Sequence[PriceObservation] | None,
    ) -> PriceAnomaly | None:
        if self._anomaly_rules is None or self._lookback is None:
            return None
        history = self._read_history(offer, twins, self._lookback, shared)
        return detect_anomaly(offer, history, self._anomaly_rules, seller)

    def _drop_history(self, offer: Offer, decision: _Decision) -> tuple[PriceObservation, ...]:
        """The price history the Great Deal price drop reads (ADR 0069); empty when it is off."""
        drop = self._policy.price_drop
        if drop is None:
            return ()
        return self._read_history(offer, decision.twins, drop.lookback, decision.shared)

    def _read_history(
        self,
        offer: Offer,
        twins: Sequence[StoredOffer],
        lookback: timedelta,
        shared: Sequence[PriceObservation] | None = None,
    ) -> tuple[PriceObservation, ...]:
        """The clean prices of ``offer``'s Product in ``lookback``, without its twins.

        They come from ``shared`` when the usual price already read them, or from a read now.
        """
        since = offer.observed_at - lookback
        if shared is not None:
            return tuple(o for o in shared if o.observed_at >= since)
        if self.price_history is None:
            return ()
        history = self.price_history.clean_observations(
            offer.product_key, offer.price.currency, since=since
        )
        return tuple(o for o in history if not self._is_twin(o, twins))

    def _read_ahead(
        self, offer: Offer, twins: Sequence[StoredOffer], *, radar: bool
    ) -> tuple[PriceObservation, ...] | None:
        """The history for the usual price of ``offer``, or ``None`` when it is not compared.

        It is as long as the longest window of the rules that will read it again, so that one read
        serves them all. The warning never holds a post (ADR 0117): when this read fails, the Offer
        goes on without the comparison and the other rules read for themselves, as they would
        without it.
        """
        usual = self._rules.lookback_for(offer)
        if usual is None:
            return None
        drop = self._policy.price_drop
        windows = (
            usual,
            self._lookback if radar else None,
            None if drop is None else drop.lookback,
        )
        longest = max(w for w in windows if w is not None)
        with _only_for_the_warning("price history not read, offer not compared"):
            return self._read_history(offer, twins, longest)
        return None

    def _was_marked(self, offer: Offer, *, editing: bool) -> bool | None:
        """Whether the price of a post judged before was marked: it was left out of the baseline.

        Only for an Offer that is compared: the store ceiling needs no memory. ``None``: it could
        not be read, and the post is compared again, because the warning never holds a post. An
        edit fails instead: its message stays as it is and never loses the warning.
        """
        if self.price_history is None or self._rules.lookback_for(offer) is None:
            return False
        seen = _price_observation(offer)
        if editing:
            return self.price_history.is_excluded(seen)
        with _only_for_the_warning("price mark not read, offer compared again"):
            return self.price_history.is_excluded(seen)
        return None

    def _find_twins(self, offer: Offer) -> tuple[StoredOffer, ...]:
        """The posts of the same deal that went only to the owner before ``offer`` (ADR 0111).

        Searching the posts is slow, so it is done once per decision and only when the deduplicator
        (optional: a double may not know) or the price history says there may be one.
        """
        if offer.personal_only:
            return ()
        has_twin = getattr(self._dedup, "has_personal_only_twin", None)
        if has_twin is not None and not has_twin(offer) and not self._seen_elsewhere(offer):
            return ()
        return self.offers.personal_only_twins(offer, self.dedup_window)

    def _seen_elsewhere(self, offer: Offer) -> bool:
        """Whether this price was just recorded by another post: still known after a prune."""
        if self.price_history is None:
            return False
        recent = self.price_history.clean_observations(
            offer.product_key, offer.price.currency, since=offer.observed_at - self.dedup_window
        )
        own = (offer.source, offer.observed_at)
        return any(o.price == offer.price and (o.source, o.observed_at) != own for o in recent)

    @staticmethod
    def _is_twin(seen: PriceObservation, twins: Sequence[StoredOffer]) -> bool:
        """Whether a twin recorded ``seen``: the same deal is one price, not its own history."""
        return any(
            (seen.source, seen.observed_at) == (t.source, t.offer.observed_at) for t in twins
        )

    async def _publish_perk(self, event: SourcePost, perk: Perk) -> None:
        now = self.clock()
        where = f"{event.source}/{event.post_id}"
        if perk.valid_until is not None and perk.valid_until <= now:
            self._note(f"{where}: perk already expired, not published")
            return
        cutoff = now - self.dedup_window
        self._perks_published = {k: t for k, t in self._perks_published.items() if t > cutoff}
        personal_only = event.offer.personal_only
        key = str(perk.link)
        if key in self._perks_published:
            self._note(f"{where}: perk already published, skipped")
            return
        if not personal_only:
            self._perks_published[key] = now
        niche = self._niches.classify(perk.title).niche
        for destination in self._router.route(
            market=self.market,
            niche=niche,
            kind=AlertKind.PERK,
            source=event.source,
            store=perk.link.retailer or event.offer.store,
            personal_only=personal_only,
        ):
            # A marked Perk never uses up the window of the public ones (ADR 0111): what the owner
            # got is remembered for each personal Destination, and only after it was delivered.
            told = f"personal-only {key} {destination.id}"
            if destination.is_personal and told in self._perks_published:
                self._note(f"{where}: perk already sent to {destination.id}, skipped")
                continue
            link = await publishable_link(destination, perk.link, self.affiliator)
            if self._link_too_long(event.source, event.post_id, destination, link):
                continue
            message = _clean_preview(
                self.formatter.perk(perk, link=link, niche=niche, market=self.market),
                link,
                perk.link,
            )
            publisher = self.publishers[destination.publisher]
            try:
                await self._send(
                    destination,
                    lambda: publisher.publish(destination, message),  # noqa: B023
                    what=f"publish to {destination.id}",
                )
                if personal_only:
                    self._perks_published[told] = now
            except MessageRejectedError as error:
                self._note(
                    f"{event.source}/{event.post_id}: destination {destination.id} "
                    f"rejected perk ({error.reason})"
                )

    def _on_unchecked(self, event: UncheckedPost) -> None:
        """Compare a post known only by its text with the personal alerts, and nothing else.

        Everything a public message, the storefront, a baseline price or the enrichment model reads
        comes from the repositories, the deduplicator, the Router or the dispatcher. None of them
        may be used here (ADR 0116): nobody checked the product, the price or the seller.
        """
        if self.subscribers is None or not self.subscribers.unchecked_open():
            return
        raw = event.offer
        if isinstance(raw.title, str) and classify_perk(raw.title, self.config.perks):
            return  # a Perk is not a priced product: a checked one alerts no subscriber either
        try:
            offer = self._normalizer.normalize(raw)
        except OfferError as error:
            raise MalformedPostError(str(error)) from error
        reason = self.subscribers.dispatch_unchecked(
            self,
            event.source,
            event.post_id,
            offer,
            self._assign_niche(offer).niche,
            classify_offer(offer, self._rules).is_possible_price_bug,
            event.post_url,
        )
        if reason is not None:
            self._note(f"{event.source}/{event.post_id}: {reason}")

    async def _on_post(self, event: SourcePost) -> None:
        raw = event.offer
        if not isinstance(raw.personal_only, bool):  # a Perk is never normalized
            raise MalformedPostError(f"personal_only must be a bool, got {raw.personal_only!r}.")
        if isinstance(raw.title, str) and (kind := classify_perk(raw.title, self.config.perks)):
            if raw.url is None:
                raise MalformedPostError("a Perk requires a link")
            try:
                perk = Perk(
                    " ".join(raw.title.split()), canonicalize(raw.url), kind, raw.valid_until
                )
            except ValueError as error:
                raise MalformedPostError(str(error)) from error
            await self._publish_perk(event, perk)
            return
        try:
            with trace("normalize"):
                offer = self._normalizer.normalize(event.offer)
        except OfferError as error:
            raise MalformedPostError(str(error)) from error
        self._posts_seen += 1
        if self._posts_seen % _PRUNE_EVERY == 0:
            self._dedup.prune(self.clock())  # expired admissions never pile up
        replay = not self.offers.save(
            event.source, event.post_id, event.posted_at, offer, event.seller
        )
        stored = self.offers.get(event.source, event.post_id)
        if replay and stored is not None and stored.admitted:
            # A replay of an admitted post (this run, or before a restart with SQLite): finish
            # what a failure left out, never more.
            # The saved Offer and time, not the replayed ones: a feed without dates re-sends the
            # item with a new time, which would record its price a second time.
            await self._admitted(
                replace(event, posted_at=stored.posted_at),
                stored.offer,
                stored.seller,
                stored.comments,
                finishing=len(stored.publications),
            )
            return
        if stored is not None and stored.offer.personal_only != offer.personal_only:
            # The post was stored, never admitted, and came again with another mark. Comments and
            # edits read the stored one, so the stricter of the two decides (ADR 0111).
            if offer.personal_only:
                self._note(f"{event.source}/{event.post_id}: sent again as personal only, skipped")
                return
            offer = replace(
                offer,
                personal_only=True,
                personal_only_reason=stored.offer.personal_only_reason,
            )
        elif stored is not None and offer.personal_only:  # an edit reads the stored reason
            offer = replace(offer, personal_only_reason=stored.offer.personal_only_reason)
        if not self._dedup.admit(offer):
            reason = "replayed post" if replay else "duplicate offer"
            self._note(f"{event.source}/{event.post_id}: {reason}, skipped")
            return
        self.offers.mark_admitted(event.source, event.post_id)
        await self._admitted(event, offer, event.seller, (), finishing=None)

    async def _admitted(
        self,
        event: SourcePost,
        offer: Offer,
        seller_info: SellerInfo | None,
        comments: Sequence[SourceComment],
        *,
        finishing: int | None,
    ) -> None:
        """Record, decide, and publish an admitted post; ``finishing`` = publications it had."""
        with trace("classify"):
            decision = self._decide(offer, seller_info, finishing)
        decision = self._record_price(offer, decision)  # idempotent on a replay
        if finishing is None:
            for name in (
                o.item.name
                for o in find_resale_opportunities(offer, self._curated, decision.seller)
                if not o.automatic_alert
            ):
                self._note(
                    f"{event.source}/{event.post_id}: resale opportunity for {name} not alerted "
                    "(caution seller)"
                )
            if decision.suppressed_anomaly is not None:
                self._note(
                    f"{event.source}/{event.post_id}: price anomaly not alerted (caution seller)"
                )
        verdict = self._policy.evaluate(
            offer,
            decision.classification,
            comments,
            posted_at=event.posted_at,
            history=self._drop_history(offer, decision),
        )
        with trace("publish"):
            await self._publish(event.source, event.post_id, offer, decision, verdict.is_great_deal)
        if finishing is not None:
            stored = self.offers.get(event.source, event.post_id)
            done = stored is not None and len(stored.publications) > finishing
            outcome = "missing publications done" if done else "skipped"
            self._note(f"{event.source}/{event.post_id}: replayed post, {outcome}")

    def _watch_details(self, offer: Offer, kind: AlertKind, decision: _Decision) -> tuple[str, ...]:
        if kind != AlertKind.WATCH_MATCH or self.price_history is None:
            return ()
        # File watches have no verified attributes. Scope evidence to this listing.
        candidate = VariantObservation(
            VariantIdentity(str(offer.product_key), offer.market, "unknown"),
            _price_observation(offer, exclude=decision.classification.exclude_from_baseline),
        )
        evidence = WatchEvidenceService(self.price_history).evidence(candidate)
        return (format_watch_evidence(*evidence),)

    def _record_price(self, offer: Offer, decision: _Decision) -> _Decision:
        """Register the Discovered Product and its price (a price bug never enters a baseline).

        Returns the decision to publish: see ``_store_mark``.
        """
        if self.price_history is None:
            return decision
        title = offer.title
        if offer.personal_only:
            # The deal assistant hands product names to a model: a doubtful title is not one.
            known = self.price_history.get_product(offer.product_key)
            title = str(offer.product_key) if known is None else known.title
        self.price_history.upsert_product(offer.product_key, title, offer.market, offer.observed_at)
        recorded = self.price_history.clean_observations(
            offer.product_key, offer.price.currency, since=offer.observed_at - self.dedup_window
        )
        if not any(self._is_twin(o, decision.twins) for o in recorded):
            excluded = decision.classification.exclude_from_baseline
            if self.price_history.record(_price_observation(offer, exclude=excluded)):
                return decision
        return self._store_mark(offer, decision)

    def _store_mark(self, offer: Offer, decision: _Decision) -> _Decision:
        """Leave a price marked now out of the baseline, where a post recorded it as a clean one.

        The price of ``offer`` goes first: it is what an edit or a comment looks for
        (``_was_marked``), so a mark that only the usual price gave and that cannot be stored is not
        given either, and nothing else changes. Then the ones of its twins, each found by its own
        price; one that fails stays, and the next comment or try of the post does it (ADR 0118).
        """
        if self.price_history is None or not decision.classification.marked_by_price:
            return decision
        seen = _price_observation(offer, exclude=True)
        stored = False
        with _only_for_the_warning("price mark not stored, usual price ignored"):
            if not self.price_history.record(seen):
                self.price_history.exclude(seen)
            stored = True
        if not stored:
            return replace(decision, classification=decision.unstored)
        with _only_for_the_warning("price of a twin still in the baseline"):
            for twin in decision.twins:
                self.price_history.exclude(_price_observation(twin.offer))
        return decision

    async def _on_comments(self, event: NewComments) -> None:
        brought = self.coupons.by_post(event.source, event.post_id)
        if brought:
            await self._coupon_comments(event, brought)
            return
        stored = self.offers.get(event.source, event.post_id)
        if stored is None:
            self._note(f"{event.source}/{event.post_id}: comments on an unknown post")
            return
        if not stored.admitted:
            self._note(f"{event.source}/{event.post_id}: comments on a skipped post")
            return
        self.offers.add_comments(event.source, event.post_id, event.comments)
        comments = (*stored.comments, *event.comments)
        decision = self._decide(stored.offer, stored.seller, len(stored.publications))
        decision = self._store_mark(stored.offer, decision)  # a message may say it only now
        verdict = self._policy.evaluate(
            stored.offer,
            decision.classification,
            comments,
            posted_at=stored.posted_at,
            history=self._drop_history(stored.offer, decision),
        )
        if verdict.is_great_deal:
            with trace("offer", telemetry=self.telemetry), trace("publish"):
                await self._publish(event.source, event.post_id, stored.offer, decision, True)

    async def _on_text(self, event: PostText) -> None:
        """Coupons of a post's text (ADR 0070, ADR 0071); a text seen again is an edited post."""
        where = f"{event.source}/{event.post_id}"
        found = parse_coupons(event.text, posted_at=event.posted_at)
        brought = self.coupons.by_post(event.source, event.post_id)
        if brought:  # the source sent the post again: it was edited
            codes = {c.code for c in found}
            live = [s for s in brought if s.ended_at is None]
            said = ended_codes(event.text, [s.coupon.code for s in brought])
            if said == frozenset():  # "esgotado" naming no code: the whole post ended
                said = frozenset(s.coupon.code for s in live)
            for stored in live:
                if stored.coupon.code in (said or ()) or stored.coupon.code not in codes:
                    await self._end_coupon(where, stored)
            known = {s.coupon.code for s in brought}
            found = tuple(c for c in found if c.code not in known)
        elif found and says_ended(event.text):
            self._note(f"{where}: coupons already ended in the post, not published")
            return
        if (
            found
            and self.feature_flags is not None
            and not self.feature_flags.is_enabled(FLAG_COUPONS, default=True)
        ):
            self._note(f"{where}: coupons disabled by feature flag")
            return
        for coupon in found:
            # Keep the lookup and first successful delivery together across Sources.
            async with self._coupon_lock(coupon):
                await self._publish_coupon(where, event, coupon)

    def _coupon_lock(self, coupon: Coupon) -> asyncio.Lock:
        return self._coupon_locks.setdefault((coupon.store, coupon.code), asyncio.Lock())

    async def _publish_coupon(self, where: str, event: PostText, coupon: Coupon) -> None:
        if coupon.valid_until is not None and coupon.valid_until <= self.clock():
            self._note(f"{where}: coupon {coupon.code} already expired, not published")
            return
        live = self.coupons.find_live(coupon.store, coupon.code, event.posted_at)
        if live is not None:
            self._note(f"{where}: coupon {coupon.code} already published, skipped")
            return
        destinations = self._router.route(
            market=self.market,
            niche=UNCATEGORIZED,
            kind=AlertKind.COUPON,
            source=event.source,
            store=coupon.store,
        )
        if not destinations:
            self._note(f"{where}: coupon {coupon.code} has no destination")
            return
        # The store's own page, never the post's link (ADR 0071); None: the code goes out alone.
        message = self.formatter.coupon(coupon, link=coupon_page(coupon.store), market=self.market)
        stored: StoredCoupon | None = None
        for destination in destinations:
            publisher = self.publishers[destination.publisher]
            try:
                publication_id = await self._send(
                    destination,
                    lambda: publisher.publish(destination, message),  # noqa: B023
                    what=f"publish to {destination.id}",
                )
            except MessageRejectedError as error:
                _log.warning(
                    "message rejected by destination",
                    extra={
                        "source": event.source,
                        "post_id": event.post_id,
                        "destination": destination.id,
                        "reason": error.reason,
                    },
                )
                self._note(
                    f"{where}: destination {destination.id} rejected coupon"
                    f" {coupon.code} ({error.reason})"
                )
                continue
            if stored is None:  # saved after its first delivery: a failed one never blocks it
                stored = self.coupons.save(
                    coupon, source=event.source, post_id=event.post_id, seen_at=event.posted_at
                )
            self.coupons.add_publication(
                stored.id, Publication(destination.id, publication_id, self.clock())
            )

    async def _coupon_comments(self, event: NewComments, brought: tuple[StoredCoupon, ...]) -> None:
        """A comment that says a coupon ended ends the codes it names, or the post's only one."""
        where = f"{event.source}/{event.post_id}"
        live = [c for c in brought if c.ended_at is None]
        for comment in event.comments:
            said = ended_codes(comment.text, [c.coupon.code for c in brought])
            if said is None:
                continue
            named = [c for c in live if c.coupon.code in said]
            if not said and len(brought) == 1:  # "acabou" under the post's only coupon
                named = live[:]
            for stored in named:
                await self._end_coupon(where, stored)
                live.remove(stored)

    async def _edit_publication(
        self, where: str, destination: Destination, publication_id: str, message: AlertMessage
    ) -> bool:
        """Edit one published message; return False if rejected or deleted there (ADR 0072)."""
        publisher = self.publishers[destination.publisher]
        try:
            await self._send(
                destination,
                lambda: publisher.edit(publication_id, message),
                what=f"edit {publication_id}",
            )
        except MessageRejectedError as error:
            _log.warning(
                "edit rejected by destination",
                extra={
                    "publication_id": publication_id,
                    "destination": destination.id,
                    "reason": error.reason,
                },
            )
            self._note(
                f"{where}: destination {destination.id} rejected edit"
                f" of {publication_id} ({error.reason})"
            )
            return False
        except PublicationNotFoundError:
            # Someone deleted the message in the channel: there is nothing left to edit (#279).
            _log.warning(
                "published message not found, edit skipped",
                extra={"publication_id": publication_id, "destination": destination.id},
            )
            self._note(
                f"{where}: publication {publication_id} not edited, it no longer exists in"
                f" {destination.id}"
            )
            return False
        return True

    async def _end_coupon(self, where: str, stored: StoredCoupon) -> bool:
        """Mark the Coupon ended and edit every message of it (Phase 2, ADR 0036)."""
        async with self._coupon_lock(stored.coupon):
            # A concurrent clock tick or source event may already have finished this edit.
            for current in self.coupons.by_post(stored.source, stored.post_id):
                if current.id == stored.id and current.ended_at is None:
                    await self._edit_ended_coupon(where, current)
                    self.coupons.end(current.id, self.clock())
                    self._note(f"{where}: coupon {current.coupon.code} ended")
                    return True
            return False

    async def _edit_ended_coupon(self, where: str, stored: StoredCoupon) -> None:
        message = self.formatter.coupon(
            stored.coupon, link=coupon_page(stored.coupon.store), market=self.market, ended=True
        )
        destinations = {d.id: d for d in self._router.destinations}
        for publication in stored.publications:
            destination = destinations.get(publication.destination_id)
            if destination is None:
                self._note(
                    f"{where}: publication {publication.publication_id} not edited, "
                    f"destination {publication.destination_id} is gone"
                )
                continue
            await self._edit_publication(where, destination, publication.publication_id, message)

    async def expire_coupons(self, now: datetime) -> int:
        """End every Coupon whose validity passed at ``now`` (the clock task, ADR 0071)."""
        expired = self.coupons.expired(now)
        ended = 0
        failure: Exception | None = None
        for stored in expired:
            # One coupon whose edit keeps failing must not hold back the others on every tick.
            try:
                if await self._end_coupon(f"{stored.source}/{stored.post_id}", stored):
                    ended += 1
            except Exception as error:
                failure = failure or error
        if failure is not None:  # the tick failed: the runner logs it and the next tick retries
            raise failure
        return ended

    def _link_too_long(
        self, source: str, post_id: str, destination: Destination, link: str
    ) -> bool:
        """Log and note a link no message can carry: one post must never stop the engine."""
        if link_fits(link):
            return False
        _log.warning(
            "link too long, not published",
            extra={
                "source": source,
                "post_id": post_id,
                "destination": destination.id,
                "length": len(link),
            },
        )
        self._note(f"{source}/{post_id}: link too long for {destination.id}, not published")
        return True

    async def _deliver(
        self,
        source: str,
        post_id: str,
        offer: Offer,
        url: CanonicalUrl,
        decision: _Decision,
        destination: Destination,
        kind: AlertKind,
        found: Found,
    ) -> bool:
        """Format, publish, and record one alert to ``destination``; False if rejected."""
        if offer.personal_only and not destination.is_personal:  # the Router already refused it
            raise RuntimeError("an Offer marked personal only was routed to a public Destination.")
        link = await publishable_link(destination, url, self.affiliator)
        if self._link_too_long(source, post_id, destination, link):
            return False
        details = self._watch_details(offer, kind, decision)

        def build() -> AlertMessage:
            # Built again for every attempt: a long queue wait can make the offer stale.
            message = self.formatter.alert(
                offer,
                kind=kind,
                link=link,
                action=shopper_action(offer, link, now=self.clock()),
                seller=decision.seller,
                niche=decision.niche,
                resale=found if isinstance(found, ResaleOpportunity) else None,
                anomaly=found if isinstance(found, PriceAnomaly) else None,
                watch=found if isinstance(found, WatchMatch) else None,
                price_bug=decision.classification.is_possible_price_bug,
                details=details,
            )
            return _clean_preview(message, link, url)

        build()  # a message that cannot be built never publishes
        alert = _published_alert(kind, found)  # built first: a bad one never publishes
        publisher = self.publishers[destination.publisher]
        try:
            publication_id = await self._send(
                destination,
                lambda: publisher.publish(destination, build()),
                what=f"publish to {destination.id}",
            )
        except MessageRejectedError as error:
            _log.warning(
                "message rejected by destination",
                extra={
                    "source": source,
                    "post_id": post_id,
                    "destination": destination.id,
                    "reason": error.reason,
                },
            )
            self._note(
                f"{source}/{post_id}: destination {destination.id} rejected message"
                f" ({error.reason})"
            )
            return False
        self.offers.add_publication(
            source,
            post_id,
            Publication(destination.id, publication_id, self.clock(), alert),
        )
        return True

    async def _publish(
        self, source: str, post_id: str, offer: Offer, decision: _Decision, great_deal: bool
    ) -> None:
        if self.delivery is None and self.dispatcher is None:
            await self._route_post(source, post_id, offer, decision, great_deal)
            return
        # Concurrent replays must see the receipts of the first dispatch.
        async with self._publishing.setdefault((source, post_id), asyncio.Lock()):
            # Nothing of a personal-only Offer goes to a model (ADR 0111).
            if self.dispatcher is None or offer.personal_only:
                await self._route_post(source, post_id, offer, decision, great_deal)
                return
            before = self.offers.get(source, post_id)
            try:
                await self._route_post(source, post_id, offer, decision, great_deal)
            finally:
                after = self.offers.get(source, post_id)
                # Only the first round of public publications: the post may have ended since.
                if _has_public_receipt(after) and not _has_public_receipt(before):
                    self.dispatcher.submit(self, source, post_id, offer)

    async def _route_post(
        self, source: str, post_id: str, offer: Offer, decision: _Decision, great_deal: bool
    ) -> None:
        stored = self.offers.get(source, post_id)
        served = set() if stored is None else set(stored.destination_ids)
        url = offer.url
        if url is None:
            self._note(f"{source}/{post_id}: no link to publish")
            return
        if self.subscribers is not None:
            self.subscribers.dispatch(
                self,
                source,
                post_id,
                offer,
                decision.niche,
                decision.classification.is_possible_price_bug,
                served,
                lambda: self._watch_details(offer, AlertKind.WATCH_MATCH, decision),
            )
        told = self._owner_told(decision.twins)
        pending = []
        single = self._router.is_single_channel(offer.store)
        by_id = {d.id: d for d in self._router.destinations}
        in_a_channel = single and any(d in by_id and not by_id[d].is_personal for d in served)
        for kind, found in decision.alerts:
            for destination in self._router.route(
                market=offer.market,
                niche=decision.niche,
                also=decision.also,
                kind=kind,
                source=source,
                great_deal=great_deal,
                store=offer.store,
                personal_only=offer.personal_only,
            ):
                if destination.id in served:
                    continue
                if (mine := told.get((destination.id, kind))) and destination.is_personal:
                    self.offers.add_publication(source, post_id, mine)
                    served.add(destination.id)
                    continue
                if in_a_channel and not destination.is_personal:
                    self._note(
                        f"{source}/{post_id}: {offer.store} Offer already in a channel, not added"
                        f" to {destination.id} (one channel only, ADR 0063)"
                    )
                    continue
                if self.delivery is not None and not single:
                    pending.append(
                        self._deliver(
                            source, post_id, offer, url, decision, destination, kind, found
                        )
                    )
                    served.add(destination.id)
                    continue
                delivered = await self._deliver(
                    source, post_id, offer, url, decision, destination, kind, found
                )
                served.add(destination.id)
                if delivered:
                    in_a_channel = in_a_channel or (single and not destination.is_personal)
        republish = self._router.republishes(source, personal_only=offer.personal_only)
        for match in decision.watch_matches:
            for dest_id in match.rule.destinations:
                destination = by_id[dest_id]
                if destination.id in served:
                    continue
                if not (destination.is_personal or republish):
                    continue
                if (mine := told.get((dest_id, AlertKind.WATCH_MATCH))) and destination.is_personal:
                    self.offers.add_publication(source, post_id, mine)
                    served.add(dest_id)
                    continue
                work = self._deliver(
                    source, post_id, offer, url, decision, destination, AlertKind.WATCH_MATCH, match
                )
                if self.delivery is None:
                    await work
                else:
                    pending.append(work)
                served.add(destination.id)
        if pending:
            results = await asyncio.gather(*pending, return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result

    @staticmethod
    def _owner_told(twins: Sequence[StoredOffer]) -> dict[tuple[str, AlertKind], Publication]:
        """What the personal-only twins of a public Offer already told each Destination.

        The Offer takes those messages over (ADR 0111): the owner gets no second one, and a Phase 2
        edit gives the message the good title.
        """
        return {
            (publication.destination_id, publication.alert.kind): publication
            for twin in twins
            for publication in twin.publications
            if publication.alert is not None
        }

    async def add_details(
        self, source: str, post_id: str, details: Sequence[str] = (), *, ended: bool = False
    ) -> int:
        """Phase 2: edit every publication of a post with the whole new message; how many.

        Each publication is rendered again from its stored alert (ADR 0038). A publication whose
        Destination left the configuration is noted and not edited; one recorded without its
        alert, or whose curated item no longer gives a Resale Opportunity, is edited as the
        Offer's classification.
        """
        if ended and self.dispatcher is not None:
            await self.dispatcher.invalidate(source, post_id)
        stored = self.offers.get(source, post_id)
        if stored is None:
            raise LookupError(f"post {post_id!r} of {source!r} was never handled.")
        where = f"{source}/{post_id}"
        decision = self._decide(stored.offer, stored.seller, len(stored.publications), editing=True)
        edited = 0
        destinations = {d.id: d for d in self._router.destinations}
        for publication in stored.publications:
            if (
                is_subscriber_receipt(publication.destination_id)
                and publication.alert
                and publication.alert.kind == AlertKind.WATCH_MATCH
            ):
                continue
            keeper = (
                self.offers.taken_over_by(source, post_id, publication)
                if stored.offer.personal_only
                else None
            )
            if keeper is not None:
                # It shows the good title now: this post would write the doubtful one back.
                self._note(
                    f"{where}: publication {publication.publication_id} not edited, it belongs to "
                    f"{'/'.join(keeper)}" + (", so the end was not shown" if ended else "")
                )
                continue
            destination = destinations.get(publication.destination_id)
            if destination is None:
                self._note(
                    f"{where}: publication {publication.publication_id} not edited, "
                    f"destination {publication.destination_id} is gone"
                )
                continue
            if stored.offer.personal_only and not destination.is_personal:
                self._note(
                    f"{where}: publication {publication.publication_id} not edited, the Offer is "
                    f"personal only and {destination.id} is public now"
                )
                continue
            kind, found = self._alert_of(where, publication, stored.offer, decision)
            link = await publishable_link(destination, stored.offer.url, self.affiliator)  # type: ignore[arg-type]
            if self._link_too_long(source, post_id, destination, link):
                continue
            message = self.formatter.alert(
                stored.offer,
                kind=kind,
                link=link,
                action=shopper_action(stored.offer, link, now=self.clock()),
                seller=decision.seller,
                niche=decision.niche,
                resale=found if isinstance(found, ResaleOpportunity) else None,
                anomaly=found if isinstance(found, PriceAnomaly) else None,
                watch=found if isinstance(found, WatchMatch) else None,
                price_bug=decision.classification.is_possible_price_bug,
                details=(*self._watch_details(stored.offer, kind, decision), *details),
                ended=ended,
            )
            message = _clean_preview(message, link, stored.offer.url)  # type: ignore[arg-type]
            if await self._edit_publication(
                where, destination, publication.publication_id, message
            ):
                edited += 1
        return edited

    def _alert_of(
        self, where: str, publication: Publication, offer: Offer, decision: _Decision
    ) -> tuple[AlertKind, Found]:
        """The alert a publication carried, rebuilt from what was stored (ADR 0038)."""
        alert = publication.alert
        fallback: tuple[AlertKind, Found] = (AlertKind(decision.classification.kind.value), None)
        if alert is None:
            return fallback  # recorded before migration 0002
        median, samples = alert.anomaly_median, alert.anomaly_samples
        if median is not None and samples is not None:
            drop = drop_percent(median.amount, offer.price.amount)
            return alert.kind, PriceAnomaly(offer, median, drop, samples, decision.seller)
        if alert.watch_rule_id is not None:
            rule = next((r for r in self._watches if r.id == alert.watch_rule_id), None)
            if rule is not None:
                return alert.kind, WatchMatch(rule, offer)
            self._note(
                f"{where}: watch rule {alert.watch_rule_id} is gone, "
                f"{publication.publication_id} edited as {fallback[0].value}"
            )
            return fallback
        if alert.curated_item_id is not None:
            opportunity = next(
                (
                    o
                    for o in find_resale_opportunities(offer, self._curated, decision.seller)
                    if o.item.id == alert.curated_item_id
                ),
                None,
            )
            if opportunity is not None:
                return alert.kind, opportunity
            self._note(
                f"{where}: curated item {alert.curated_item_id} no longer matches, "
                f"{publication.publication_id} edited without its margin"
            )
            return fallback
        return alert.kind, None


def _has_public_receipt(stored: StoredOffer | None) -> bool:
    return stored is not None and any(not is_subscriber_receipt(d) for d in stored.destination_ids)


def _clean_preview(message: AlertMessage, link: str, url: CanonicalUrl) -> AlertMessage:
    """``message`` with the Canonical URL to preview when ``link`` is not it (ADR 0099)."""
    if link == url.value or not link_fits(url.value):
        return message
    return replace(message, preview_url=url.value)


@contextmanager
def _only_for_the_warning(otherwise: str) -> Iterator[None]:
    """What only the price warning needs: a failure is logged and never holds a post (ADR 0117)."""
    try:
        yield
    except Exception as error:  # any adapter; its text may name the product, so only the type
        _log.warning(otherwise, extra={"error": type(error).__name__})


def _price_observation(offer: Offer, *, exclude: bool = False) -> PriceObservation:
    return PriceObservation(
        offer.product_key,
        offer.price,
        offer.observed_at,
        offer.source,
        exclude_from_baseline=exclude,
    )
