"""Synthetic delivery bursts and replay through Engine.handle."""

import asyncio
import itertools
from datetime import UTC, datetime, timedelta

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.app.delivery import DeliveryQueues, RetryAfterError
from uirasu.app.engine import Engine
from uirasu.app.retry import RetryPolicy
from uirasu.app.subscriber_delivery import SubscriberDelivery
from uirasu.app.subscriber_watches import SubscriberWatches, SubscriberWatchMatcher
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import Destination, DestinationKind
from uirasu.ports.source import SourcePost
from uirasu.ports.subscriber_watches import WatchStoreBusyError

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 17, tzinfo=UTC)


class Clock:
    now = 0

    async def sleep(self, delay):
        await asyncio.sleep(0)
        self.now += delay

    def queues(self):
        return DeliveryQueues(1, 5, clock=lambda: self.now, sleep=self.sleep)


def personal(owner):
    return Destination(owner, DestinationKind.PERSONAL, "terminal", owner)


def test_burst(tmp_path):
    store = SqliteSubscriberWatchStore(tmp_path / "watches.db")
    ticks = itertools.count()
    service = SubscriberWatches(
        store, MARKET_BR, clock=lambda: NOW + timedelta(seconds=next(ticks))
    )
    recipients = {}
    fields = {"name": "Cooler", "required_words": ["cooler"]}
    for i in range(500):
        owner = f"user-{i}"
        recipients[owner] = personal(owner)
        service.create(owner, fields, request_id="first")
    service.create("user-1", fields, request_id="second")
    for owner in ("wrong", "group"):
        service.create(owner, fields, request_id="first")
    recipients["wrong"] = personal("other")
    recipients["group"] = Destination("group", DestinationKind.THIRD_PARTY, "terminal", "channel")
    subscribers = SubscriberDelivery(SubscriberWatchMatcher(store), recipients)
    config = load_config(DEFAULT_CONFIG)
    rule = config.routing_rules[1].model_copy(
        update={"niche": "*", "destinations": ("public-general", "public-hardware")}
    )
    config = config.model_copy(update={"routing_rules": (rule,)})
    clock = Clock()
    attempts = []
    sent = {}

    class Publisher:
        async def publish(self, destination, message):
            owner = destination.id
            attempts.append((owner, clock.now))
            if owner == "user-0":
                raise PermissionError
            if owner == "user-2" and sum(k == owner for k, _ in attempts) == 1:
                raise RetryAfterError(10)
            sent.setdefault(owner, []).append(message)
            return f"msg-{len(attempts)}"

    engine = Engine(
        config,
        {"terminal": Publisher()},
        InMemoryOfferRepository(),
        delivery=clock.queues(),
        subscribers=subscribers,
        price_history=InMemoryPriceHistoryRepository(),
        retry=RetryPolicy(delays=()),
    )
    raw = RawOffer(
        title="Water Cooler",
        price="199,90",
        source="example",
        observed_at=NOW,
        url="https://www.kabum.com.br/produto/900002/water-cooler",
        store="kabum",
    )
    event = SourcePost("example", "post", NOW, raw)

    async def run():
        await asyncio.gather(engine.handle(event), engine.handle(event))
        await asyncio.wait_for(subscribers.drain(), timeout=10)
        assert len(attempts) == 504
        assert sum(name == "user-0" for name, _ in attempts) == 2
        assert {i for i, (name, _) in enumerate(attempts) if name.startswith("public")} == {1, 3}
        assert all(b[1] - a[1] >= 1 for a, b in itertools.pairwise(attempts))
        first, last = [t for name, t in attempts if name == "user-2"]
        assert last - first >= 10
        await engine.handle(event)
        await asyncio.wait_for(subscribers.drain(), timeout=10)
        assert len(attempts) == 505
        assert attempts[-1][0] == "user-0"
        assert len(sent) == 501
        assert all(len(messages) == 1 for messages in sent.values())
        assert any("45 dias" in line for line in sent["user-1"][0].details)
        assert "Alerta: Cooler" in sent["user-1"][0].details

    try:
        asyncio.run(run())
    finally:
        store.close()


@pytest.mark.parametrize("wide", [True, False])
def test_limits_survive_exhaustion_across_lanes(wide):
    clock = Clock()
    queues = clock.queues()
    retry = RetryPolicy(attempts=1)

    async def fail():
        raise RetryAfterError(12, bot_wide=wide)

    async def stamp():
        return clock.now

    async def run():
        with pytest.raises(RetryAfterError):
            await queues.call(personal("a"), fail, retry)
        assert await queues.call(personal("b"), stamp, retry) == (12 if wide else 1)
        alias = Destination("alias", DestinationKind.THIRD_PARTY, "terminal", "a")
        assert await queues.call(alias, stamp, retry) == (13 if wide else 12)
        assert await queues.call(personal("a"), stamp, retry) == (18 if wide else 17)

    asyncio.run(run())


def test_owner_pauses_during_retry(tmp_path):
    store = SqliteSubscriberWatchStore(tmp_path / "private.db")
    service = SubscriberWatches(store, MARKET_BR)
    watch = service.create(
        "owner", {"name": "Shoes", "required_words": ["shoes"]}, request_id="create"
    )
    templated = service.set_template(
        "owner", watch.id, "Deal {price}", expected_revision=1, request_id="template"
    )
    subscribers = SubscriberDelivery(SubscriberWatchMatcher(store), {"owner": personal("owner")})
    messages = []

    class Publisher:
        async def publish(self, destination, message):
            messages.append(message)
            service.pause("owner", watch.id, expected_revision=templated.revision)
            raise RetryAfterError(3)

    engine = Engine(
        load_config(DEFAULT_CONFIG).model_copy(update={"routing_rules": ()}),
        {"terminal": Publisher()},
        InMemoryOfferRepository(),
        delivery=Clock().queues(),
        subscribers=subscribers,
        retry=RetryPolicy(delays=()),
    )
    raw = RawOffer(
        title="Shoes",
        price="199,90",
        source="example",
        observed_at=NOW,
        url="https://www.amazon.com.br/dp/B0EXAMPLE1?tag=other",
        store="amazon",
    )

    async def run():
        await engine.handle(SourcePost("example", "shoes", NOW, raw))
        await asyncio.wait_for(subscribers.drain(), timeout=10)
        assert len(messages) == 1
        assert "Deal R$ 199,90" in messages[0].details
        assert messages[0].link == "https://www.amazon.com.br/dp/B0EXAMPLE1"
        assert not engine.offers.get("example", "shoes").publications

    try:
        asyncio.run(run())
    finally:
        store.close()


def test_slow_recipient_holds_only_its_target():
    async def run():
        queues = Clock().queues()
        started = asyncio.Event()
        release = asyncio.Event()
        order = []

        async def slow():
            started.set()
            await release.wait()
            order.append("slow")

        async def fast():
            order.append("fast")

        retry = RetryPolicy()
        first = asyncio.create_task(queues.call(personal("slow"), slow, retry))
        await started.wait()
        second = asyncio.create_task(queues.call(personal("slow"), fast, retry))
        await asyncio.wait_for(queues.call(personal("other"), fast, retry), timeout=1)
        assert not second.done()
        release.set()
        await asyncio.gather(first, second)
        assert order == ["fast", "slow", "fast"]

    asyncio.run(run())


def test_an_invalid_entry_never_removes_a_valid_recipient():
    store = SqliteSubscriberWatchStore(":memory:")
    try:
        valid = personal("owner")
        foreign = Destination("other", DestinationKind.PERSONAL, "terminal", valid.target)
        subscribers = SubscriberDelivery(
            SubscriberWatchMatcher(store), {"owner": valid, "stranger": foreign}
        )
        assert dict(subscribers.recipients) == {"owner": valid}
    finally:
        store.close()


def test_a_locked_store_during_the_reread_is_retried(tmp_path):
    store = SqliteSubscriberWatchStore(tmp_path / "private.db")
    service = SubscriberWatches(store, MARKET_BR)
    service.create("owner", {"name": "Shoes", "required_words": ["shoes"]}, request_id="create")

    class LockedOnce:
        def __init__(self, inner):
            self.inner = inner
            self.locked = True

        def get(self, owner, watch_id):
            if self.locked:
                self.locked = False
                raise WatchStoreBusyError("locked")
            return self.inner.get(owner, watch_id)

        def __getattr__(self, name):
            return getattr(self.inner, name)

    matcher = SubscriberWatchMatcher(store)
    matcher.repository = LockedOnce(store)
    subscribers = SubscriberDelivery(matcher, {"owner": personal("owner")})
    messages = []

    class Publisher:
        async def publish(self, destination, message):
            messages.append(message)
            return "sent-1"

    engine = Engine(
        load_config(DEFAULT_CONFIG).model_copy(update={"routing_rules": ()}),
        {"terminal": Publisher()},
        InMemoryOfferRepository(),
        delivery=Clock().queues(),
        subscribers=subscribers,
        retry=RetryPolicy(delays=()),
    )
    raw = RawOffer(
        title="Shoes",
        price="199,90",
        source="example",
        observed_at=NOW,
        url="https://www.amazon.com.br/dp/B0EXAMPLE1",
        store="amazon",
    )

    async def run():
        await engine.handle(SourcePost("example", "shoes", NOW, raw))
        await asyncio.wait_for(subscribers.drain(), timeout=10)
        assert len(messages) == 1
        assert not matcher.repository.locked

    try:
        asyncio.run(run())
    finally:
        store.close()
