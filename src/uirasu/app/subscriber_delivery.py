"""Dispatch owner-only alerts through a trusted private address book.

The address book is either a fixed mapping given at creation or, in the pilot (ADR 0086), the
subscriber registry: then the address is read on every dispatch and again right before sending,
so ``/parar`` or a block stops delivery at once without deleting any watch.
"""

import asyncio
import logging
import re
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from hashlib import sha256
from types import MappingProxyType
from typing import TYPE_CHECKING

from uirasu.app.subscriber_watches import SubscriberWatchMatcher
from uirasu.domain.offer import Offer
from uirasu.domain.routing import AlertKind, Destination
from uirasu.domain.shopper_action import shopper_action
from uirasu.domain.subscriber_watch import SubscriberWatchMatch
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
        for match in self.matcher.matches(offer, niche=niche):
            owner = match.recipient
            try:
                destination = self.destination(owner)
            except Exception as error:
                # Never let one owner's address lookup stop editorial publication.
                _log.warning(
                    "Subscriber address unavailable", extra={"error_type": type(error).__name__}
                )
                continue
            if destination is None:
                continue
            receipt = "subscriber-" + sha256(owner.encode()).hexdigest()[:48]
            key = (source, post_id, receipt)
            if receipt in served or key in self._pending:
                continue
            if details is None:
                try:
                    details = evidence()
                except Exception as error:
                    _log.warning("History unavailable", extra={"error_type": type(error).__name__})
                    details = ()
            task = asyncio.create_task(
                self._send(engine, key, match, destination, niche, price_bug, details)
            )
            self._pending[key] = task
            task.add_done_callback(lambda _, k=key: self._pending.pop(k, None))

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
        try:
            queues = engine.delivery
            offer = match.offer
            if queues is None or offer.url is None:
                return
            line = engine.formatter.subscriber_watch_line(match)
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
                    details=(line, *details),
                )
                return replace(base, kind=AlertKind.WATCH_MATCH)

            build()  # a message that cannot be built never enters the queue
            publisher = engine.publishers[destination.publisher]

            attempted = [engine.clock()]

            async def publish() -> str | None:
                attempted[0] = engine.clock()
                current = self.matcher.repository.get(destination.id, match.watch.id)
                if current != match.watch or current.owner != destination.id:
                    return None
                if not self._open() or self.destination(destination.id) != destination:
                    return None  # paused, stopped or blocked while queued
                return await publisher.publish(destination, build())

            # A locked watch store is momentary: retry the re-read, which runs before sending.
            retry = replace(engine.retry, transient=(*engine.retry.transient, WatchStoreBusyError))
            sent = await queues.call(destination, publish, retry)
            if sent is not None:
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
