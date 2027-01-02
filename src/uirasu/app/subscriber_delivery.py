"""Dispatch owner-only alerts through a trusted private address book.

The address book is either a fixed mapping given at creation or, in the pilot (ADR 0086), the
subscriber registry: then the address is read on every dispatch and again right before sending,
so ``/parar`` or a block stops delivery at once without deleting any watch.

A post whose store link was not opened (``UncheckedPost``, ADR 0116) has its own switch, closed
unless given, and leaves no trace: no receipt, no stored Offer. What a subscriber was already told
is kept in memory for ``unchecked_window`` while that switch is open, so the same deal in several
groups is one alert. A restart may repeat it.
"""

import asyncio
import logging
import re
from collections import Counter, deque
from collections.abc import Callable, Coroutine, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from hashlib import sha256
from types import MappingProxyType
from typing import TYPE_CHECKING

from uirasu.app.subscriber_watches import SubscriberWatchMatcher
from uirasu.domain.offer import Offer
from uirasu.domain.routing import AlertKind, Destination
from uirasu.domain.shopper_action import shopper_action
from uirasu.domain.subscriber_watch import SubscriberWatchMatch
from uirasu.domain.unchecked_offer import same_deal
from uirasu.ports.offer_repository import Publication, PublishedAlert
from uirasu.ports.publisher import AlertMessage, RecipientBlockedError
from uirasu.ports.subscriber_watches import WatchStoreBusyError
from uirasu.ports.subscribers import SubscriberAddressBook

if TYPE_CHECKING:
    from uirasu.app.engine import Engine

_log = logging.getLogger(__name__)


def is_subscriber_receipt(destination_id: str) -> bool:
    return re.fullmatch(r"subscriber-[a-f0-9]{48}", destination_id) is not None


@dataclass
class SubscriberDelivery:
    """The address book binds each authenticated owner to one private destination.

    Drain before closing publishers or repositories. Watch publications are receipts
    only and never participate in operator edits.
    """

    matcher: SubscriberWatchMatcher
    recipients: Mapping[str, Destination] = field(default_factory=dict)
    address_book: SubscriberAddressBook | None = None
    reserved: frozenset[str] = frozenset()
    # The pilot's feature flag (ADR 0087): closed, no subscriber alert is queued or sent.
    enabled: Callable[[], bool] | None = None
    # The switch of alerts without a checked link (ADR 0116): closed unless one is given.
    unchecked: Callable[[], bool] | None = None
    unchecked_window: timedelta = timedelta(hours=6)
    # What each owner was told: in memory only, so a restart may repeat an alert. ``_expiry`` holds
    # the same entries in the order they were sent, to drop the old ones without a search.
    _told: dict[str, deque[Offer]] = field(default_factory=dict, init=False)
    _expiry: deque[tuple[datetime, str]] = field(default_factory=deque, init=False)
    _pending: dict[tuple[str, str, str], asyncio.Task[None]] = field(
        default_factory=dict, init=False
    )

    def __post_init__(self) -> None:
        valid = {
            owner: d for owner, d in self.recipients.items() if d.is_personal and d.id == owner
        }
        counts = Counter(d.target.strip() for d in valid.values())
        self.recipients = MappingProxyType(
            {owner: d for owner, d in valid.items() if counts[d.target.strip()] == 1}
        )

    def _open(self) -> bool:
        if self.enabled is None:
            return True
        try:
            return bool(self.enabled())
        except Exception:
            return False  # fail closed, like the intake

    def unchecked_open(self) -> bool:
        """Whether a post without a checked link may alert anybody now (ADR 0116)."""
        if self.unchecked is None or not self._open():
            return False
        try:
            return bool(self.unchecked())
        except Exception:
            return False

    def _forget_expired(self, now: datetime) -> None:
        while self._expiry and now - self._expiry[0][0] >= self.unchecked_window:
            _, owner = self._expiry.popleft()
            self._told[owner].popleft()
            if not self._told[owner]:
                del self._told[owner]

    def _already_told(self, owner: str, offer: Offer, now: datetime) -> bool:
        self._forget_expired(now)
        return any(same_deal(offer, told) for told in self._told.get(owner, ()))

    def _remember(self, owner: str, offer: Offer, now: datetime) -> None:
        if not self.unchecked_open():
            return  # switched off, nothing reads it
        self._forget_expired(now)
        self._told.setdefault(owner, deque()).append(offer)
        self._expiry.append((now, owner))

    def destination(self, owner: str) -> Destination | None:
        """The owner's private Destination now; never an operator target (``reserved``)."""
        if self.address_book is None:
            return self.recipients.get(owner)
        found = self.address_book.destination(owner)
        if (
            found is None
            or not found.is_personal
            or found.id != owner
            or found.target.strip() in self.reserved
        ):
            return None
        return found

    def dispatch(
        self,
        engine: "Engine",
        source: str,
        post_id: str,
        offer: Offer,
        niche: str,
        price_bug: bool,
        served: set[str],
        evidence: Callable[[], tuple[str, ...]],
    ) -> None:
        if offer.personal_only or not self._open():
            return  # a subscriber is not the owner (ADR 0111)
        details = None
        for match, destination in self._addressed(offer, niche):
            receipt = "subscriber-" + sha256(match.recipient.encode()).hexdigest()[:48]
            key = (source, post_id, receipt)
            if receipt in served or key in self._pending:
                continue
            if details is None:
                try:
                    details = evidence()
                except Exception as error:
                    _log.warning("History unavailable", extra={"error_type": type(error).__name__})
                    details = ()
            self._start(key, self._send(engine, key, match, destination, niche, price_bug, details))

    def dispatch_unchecked(
        self,
        engine: "Engine",
        source: str,
        post_id: str,
        offer: Offer,
        niche: str,
        price_bug: bool,
        post_url: str | None,
    ) -> str | None:
        """Alert the owners of matching watches about a post known only by its text (ADR 0116).

        Returns why a post somebody was waiting for alerted nobody, for the engine to note.
        """
        if offer.personal_only or not self.unchecked_open():
            return None
        for match, destination in self._addressed(offer, niche):
            if post_url is None:
                return "unchecked post of a private channel, not alerted"
            if self._already_told(match.recipient, offer, engine.clock()):
                continue  # a known repeat would only delay the queue
            key = (source, post_id, f"unchecked {match.recipient}")
            if key not in self._pending:
                self._start(
                    key,
                    self._send_unchecked(
                        engine, key, match, destination, niche, price_bug, post_url
                    ),
                )
        return None

    def _addressed(
        self, offer: Offer, niche: str
    ) -> Iterator[tuple[SubscriberWatchMatch, Destination]]:
        """The watches ``offer`` matches, each with the private Destination of its owner."""
        for match in self.matcher.matches(offer, niche=niche):
            try:
                destination = self.destination(match.recipient)
            except Exception as error:
                # Never let one owner's address lookup stop editorial publication.
                _log.warning(
                    "Subscriber address unavailable", extra={"error_type": type(error).__name__}
                )
                continue
            if destination is not None:
                yield match, destination

    def _start(self, key: tuple[str, str, str], work: Coroutine[None, None, None]) -> None:
        task = asyncio.create_task(work)
        self._pending[key] = task
        task.add_done_callback(lambda _: self._pending.pop(key, None))

    async def drain(self) -> None:
        while self._pending:
            await asyncio.wait(tuple(self._pending.values()))

    async def _send(
        self,
        engine: "Engine",
        key: tuple[str, str, str],
        match: SubscriberWatchMatch,
        destination: Destination,
        niche: str,
        price_bug: bool,
        details: tuple[str, ...],
    ) -> None:
        source, post_id, receipt = key
        offer = match.offer
        if offer.url is None:
            return
        link = offer.url.value

        def build() -> AlertMessage:
            # Built again for every attempt: a long queue wait can make the offer stale.
            base = engine.formatter.alert(
                offer,
                kind=AlertKind.PROMOTION,
                link=link,
                action=shopper_action(offer, link, now=engine.clock()),
                niche=niche,
                price_bug=price_bug,
                details=(engine.formatter.subscriber_watch_line(match), *details),
            )
            # Only here: no public message says that the price may be of another item (ADR 0120).
            warnings = (*engine.formatter.price_item_warnings(offer), *base.warnings)
            return replace(base, kind=AlertKind.WATCH_MATCH, warnings=warnings)

        def record(sent: str) -> None:
            engine.offers.add_publication(
                source,
                post_id,
                Publication(
                    receipt,
                    # Receipts are never edited: keep a digest, so a Publisher id that
                    # embeds the chat id never reaches the editorial state (ADR 0087).
                    "sent-" + sha256(sent.encode()).hexdigest()[:24],
                    engine.clock(),
                    PublishedAlert(AlertKind.WATCH_MATCH, watch_rule_id=match.watch.id),
                ),
            )

        await self._through_queue(engine, match, destination, build, self._open, record)

    async def _send_unchecked(
        self,
        engine: "Engine",
        key: tuple[str, str, str],
        match: SubscriberWatchMatch,
        destination: Destination,
        niche: str,
        price_bug: bool,
        post_url: str,
    ) -> None:
        def build() -> AlertMessage:
            return engine.formatter.unchecked_alert(
                match, post_url=post_url, now=engine.clock(), niche=niche, price_bug=price_bug
            )

        def allowed() -> bool:
            # Asked again right before sending: another group may have told the owner meanwhile.
            return self.unchecked_open() and not self._already_told(
                match.recipient, match.offer, engine.clock()
            )

        def record(_: str) -> None:
            # Only a log line: the engine never stored this post, so there is no receipt to keep.
            _log.info("unchecked alert sent", extra={"source": key[0], "post_id": key[1]})

        await self._through_queue(engine, match, destination, build, allowed, record)

    async def _through_queue(
        self,
        engine: "Engine",
        match: SubscriberWatchMatch,
        destination: Destination,
        build: Callable[[], AlertMessage],
        allowed: Callable[[], bool],
        record: Callable[[str], None],
    ) -> None:
        """Send one alert through the shared queue; an error here never leaves this task."""
        attempted = [engine.clock()]
        try:
            queues = engine.delivery
            if queues is None:
                return
            build()  # a message that cannot be built never enters the queue
            publisher = engine.publishers[destination.publisher]

            async def publish() -> str | None:
                attempted[0] = engine.clock()
                current = self.matcher.repository.get(destination.id, match.watch.id)
                if current != match.watch or current.owner != destination.id:
                    return None
                if not allowed() or self.destination(destination.id) != destination:
                    return None  # paused, stopped or blocked while queued
                sent = await publisher.publish(destination, build())
                self._remember(match.recipient, match.offer, engine.clock())
                return sent

            # A locked watch store is momentary: retry the re-read, which runs before sending.
            retry = replace(engine.retry, transient=(*engine.retry.transient, WatchStoreBusyError))
            sent = await queues.call(destination, publish, retry)
            if sent is not None:
                record(sent)
        except RecipientBlockedError:
            _log.info("Subscriber blocked the bot; delivery stopped")
            if self.address_book is not None:
                try:
                    self.address_book.blocked(destination.id, at=attempted[0])
                except Exception as error:
                    _log.warning(
                        "Could not record a block", extra={"error_type": type(error).__name__}
                    )
        except Exception as error:
            _log.warning("Subscriber delivery failed", extra={"error_type": type(error).__name__})
