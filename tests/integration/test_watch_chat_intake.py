"""Telegram intake -> pilot -> watch chat -> owner-only alerts, end to end (issue #207).

Real SQLite (watch store, subscriber table, bot cursor), synthetic Telegram traffic through an
injected transport, synthetic ids and invite code. No live bot, token or network.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from uirasu.adapters.memory_feature_flags import InMemoryFeatureFlags
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.adapters.sqlite_subscribers import SqliteSubscriberRegistry, new_owner_id
from uirasu.app.engine import Engine
from uirasu.app.retry import RetryPolicy
from uirasu.app.watch_chat_intake import (
    TELEGRAM_BOT_INTERVAL,
    TELEGRAM_CHAT_INTERVAL,
    attach_watch_chat,
)
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.offer import RawOffer
from uirasu.formatting.watch_chat_texts import PT_BR_CHAT as T
from uirasu.ports.feature_flags import FLAG_UNCHECKED_ALERTS, FLAG_WATCH_CHAT
from uirasu.ports.publisher import RecipientBlockedError
from uirasu.ports.source import SourcePost, UncheckedPost
from uirasu.ports.subscribers import SubscriberRegistry

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
TOKEN = "123456:sintetico"  # noqa: S105 - a synthetic token
OTHER_TOKEN = "999:outro"  # noqa: S105 - a second synthetic token
CODE = "convite-sintetico-01"
ANA = 501
_updates = itertools.count(100)


# -- the subscriber table ----------------------------------------------------------------------


def test_registry_lives_in_the_watch_store_and_survives_a_restart(tmp_path):
    path = tmp_path / "watches.db"
    store = SqliteSubscriberWatchStore(path)
    registry = SqliteSubscriberRegistry(store)
    assert isinstance(registry, SubscriberRegistry)
    assert registry.find(ANA) is None
    joined = registry.join(ANA, now=T0)
    assert joined.owner.startswith("s-")
    assert len(joined.owner) == 18
    assert str(ANA) not in joined.owner
    assert registry.join(ANA, now=T0).owner == joined.owner
    stopped = registry.stop(joined.owner, now=T0 + timedelta(hours=1))
    assert registry.stop(joined.owner, now=T0 + timedelta(hours=2)) == stopped
    blocked = registry.mark_blocked(joined.owner, now=T0 + timedelta(hours=3))
    assert registry.mark_blocked(joined.owner, now=T0 + timedelta(hours=4)) == blocked
    assert blocked.stopped_at == T0 + timedelta(hours=1)
    assert blocked.blocked_at == T0 + timedelta(hours=3)
    unblocked = registry.unblock(joined.owner, now=T0 + timedelta(hours=5))
    assert unblocked.stopped_at == stopped.stopped_at
    assert unblocked.blocked_at is None
    # A late report of an earlier block does not undo the unblock.
    assert registry.mark_blocked(joined.owner, now=T0 + timedelta(hours=4)).blocked_at is None
    store.close()

    store = SqliteSubscriberWatchStore(path)
    registry = SqliteSubscriberRegistry(store)
    found = registry.get(joined.owner)
    assert found is not None
    assert found.blocked_at is None
    assert found.stopped_at is not None
    assert registry.join(ANA, now=T0).active
    assert registry.get("s-0000000000000000") is None
    with pytest.raises(LookupError):
        registry.stop("s-0000000000000000", now=T0)
    assert repr(registry) == "SqliteSubscriberRegistry()"
    store.close()

    raw = sqlite3.connect(path)
    try:
        tables = {row[0] for row in raw.execute("SELECT name FROM sqlite_master")}
        assert "subscribers" in tables
        assert raw.execute("SELECT count(*) FROM subscribers").fetchone()[0] == 1
    finally:
        raw.close()


def test_one_row_per_telegram_user(tmp_path):
    store = SqliteSubscriberWatchStore(tmp_path / "watches.db")
    try:
        registry = SqliteSubscriberRegistry(store, owner_factory=lambda: "s-0000000000000001")
        registry.join(ANA, now=T0)
        with pytest.raises(sqlite3.IntegrityError):
            registry.join(ANA + 1, now=T0)  # a repeated owner id is never merged
        with pytest.raises(ValueError, match="positive"):
            registry.find(-100)
        owners = {new_owner_id() for _ in range(20)}
        assert len(owners) == 20
        assert all(owner.startswith("s-") and len(owner) == 18 for owner in owners)
    finally:
        store.close()


# -- end to end --------------------------------------------------------------------------------


class Telegram:
    """A synthetic Bot API: queued getUpdates batches and every other call recorded."""

    def __init__(self) -> None:
        self.batches: list[list[dict]] = []
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, url: str, payload):
        method = url.rsplit("/", 1)[1]
        assert url.startswith("https://api.telegram.org/bot")
        if method == "getUpdates":
            await asyncio.sleep(0)  # a long poll waits on the network
            batch = self.batches.pop(0) if self.batches else []
            return 200, {"ok": True, "result": batch}
        self.calls.append((method, dict(payload)))
        return 200, {"ok": True, "result": {"message_id": 900}}

    def sent(self) -> list[dict]:
        return [payload for method, payload in self.calls if method == "sendMessage"]

    def button(self, verb: str) -> str:
        markup = self.sent()[-1]["reply_markup"]["inline_keyboard"]
        return next(
            b["callback_data"] for row in markup for b in row if f":{verb}:" in b["callback_data"]
        )


def text(uid: int, body: str) -> dict:
    who = {"id": uid, "is_bot": False}
    return {
        "update_id": next(_updates),
        "message": {
            "message_id": 1,
            "from": who,
            "chat": {"id": uid, "type": "private"},
            "text": body,
        },
    }


def tap(uid: int, data: str) -> dict:
    who = {"id": uid, "is_bot": False}
    message = {"message_id": 900, "chat": {"id": uid, "type": "private"}}
    return {
        "update_id": next(_updates),
        "callback_query": {"id": f"cb{uid}", "from": who, "message": message, "data": data},
    }


def member(uid: int, status: str) -> dict:
    who = {"id": uid, "is_bot": False}
    return {
        "update_id": next(_updates),
        "my_chat_member": {
            "from": who,
            "chat": {"id": uid, "type": "private"},
            "new_chat_member": {"status": status, "user": {"id": 1, "is_bot": True}},
        },
    }


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    async def sleep(self, delay: float) -> None:
        await asyncio.sleep(0)
        self.now += delay


class Publisher:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.blocked = False

    async def publish(self, destination, message):
        if self.blocked:
            raise RecipientBlockedError(destination.id)
        self.sent.append((destination.target, message.title))
        return f"pub-{len(self.sent)}"

    async def edit(self, publication_id, message):  # pragma: no cover - never edited
        raise AssertionError


def _offer(post: str) -> SourcePost:
    number = 900000 + int(post[1:])
    raw = RawOffer(
        title="Water Cooler",
        price="199,90",
        source="example",
        observed_at=datetime.now(UTC),
        url=f"https://www.kabum.com.br/produto/{number}/water-cooler",
        store="kabum",
    )
    return SourcePost("example", post, datetime.now(UTC), raw)


@pytest.fixture
def world(tmp_path):
    publisher = Publisher()
    engine = Engine(
        load_config(DEFAULT_CONFIG),
        {"terminal": Publisher(), "telegram": publisher},
        InMemoryOfferRepository(),
        price_history=InMemoryPriceHistoryRepository(),
        retry=RetryPolicy(delays=()),
        clock=lambda: T0,  # the same clock as the pilot registry
    )
    flags = InMemoryFeatureFlags()
    api = Telegram()
    intake = attach_watch_chat(
        engine,
        token=TOKEN,
        invite_code=CODE,
        watch_database=tmp_path / "watches.db",
        state_dir=tmp_path,
        flags=flags,
        clock=lambda: T0,
        transport=api,
    )
    clock = Clock()
    engine.delivery.clock = lambda: clock.now
    engine.delivery.sleep = clock.sleep
    intake.poller.sleep = clock.sleep
    yield engine, intake, api, flags, publisher
    intake.close()


def poll(intake, api, *updates) -> None:
    api.batches.append(list(updates))
    asyncio.run(intake.poller.run(passes=1))


def deliver(engine, post: str) -> None:
    async def run():
        await engine.handle(_offer(post))
        await engine.subscribers.drain()

    asyncio.run(run())


def test_join_create_alert_stop_and_block(world):
    engine, intake, api, flags, publisher = world
    registry = intake.pilot.registry
    assert engine.delivery.bot_interval == TELEGRAM_BOT_INTERVAL
    assert engine.delivery.target_interval == TELEGRAM_CHAT_INTERVAL

    api.batches.append([text(ANA, f"/start {CODE}")])
    asyncio.run(intake.poller.run(passes=1))
    assert api.batches
    assert api.calls == []
    api.batches.clear()

    flags.flags[FLAG_WATCH_CHAT] = True
    poll(intake, api, text(ANA, "/start codigo-errado-123"))
    assert api.sent()[-1]["text"] == T.INVITE_INVALID
    assert registry.find(ANA) is None
    poll(intake, api, text(ANA, f"/start {CODE}"))
    assert api.sent()[-1]["text"].startswith(T.WELCOME)
    assert all(CODE not in payload["text"] for payload in api.sent())
    owner = registry.find(ANA).owner

    poll(intake, api, text(ANA, "/novo water cooler"))
    poll(intake, api, tap(ANA, api.button("ok")))
    assert [method for method, _ in api.calls][-2:] == ["answerCallbackQuery", "editMessageText"]
    assert len(intake.pilot.watch_chat.watches.list(owner)) == 1

    deliver(engine, "p1")
    assert publisher.sent == [(str(ANA), "Water Cooler")]

    publisher.blocked = True
    deliver(engine, "p2")
    assert registry.find(ANA).blocked_at == T0
    publisher.blocked = False
    deliver(engine, "p3")
    assert len(publisher.sent) == 1  # blocked: nothing is sent

    poll(intake, api, member(ANA, "member"))
    assert registry.find(ANA).active
    deliver(engine, "p4")
    assert len(publisher.sent) == 2

    poll(intake, api, member(ANA, "kicked"))
    assert not registry.find(ANA).active
    poll(intake, api, text(ANA, "/alertas"))  # a new message unblocks
    assert registry.find(ANA).active

    poll(intake, api, text(ANA, "/parar"))
    assert api.sent()[-1]["text"] == T.STOPPED
    deliver(engine, "p5")
    assert len(publisher.sent) == 2
    assert len(intake.pilot.watch_chat.watches.list(owner)) == 1  # watches stay

    poll(intake, api, text(ANA, "/start"))
    assert api.sent()[-1]["text"].startswith(T.WELCOME_BACK)
    deliver(engine, "p6")
    assert len(publisher.sent) == 3


def test_a_post_without_a_checked_link_needs_its_own_flag(world):
    from uirasu.app.subscriber_watches import SubscriberWatches
    from uirasu.domain.money import MARKET_BR

    engine, intake, _api, flags, publisher = world
    flags.flags[FLAG_WATCH_CHAT] = True
    owner = intake.pilot.registry.join(ANA, now=T0).owner
    SubscriberWatches(intake.store, MARKET_BR, lambda: T0).create(
        owner, {"name": "Cooler", "required_words": ["cooler"]}, request_id="r"
    )

    def deliver_unchecked(post: str, price: str) -> None:
        async def run():
            raw = RawOffer(title="Water Cooler", price=price, source="example", observed_at=T0)
            url = f"https://t.me/canal_exemplo/{post}"
            await engine.handle(UncheckedPost("example", post, T0, raw, url))
            await engine.subscribers.drain()

        asyncio.run(run())

    deliver_unchecked("1", "199,90")
    assert publisher.sent == []
    flags.flags[FLAG_UNCHECKED_ALERTS] = True
    deliver_unchecked("2", "189,90")
    assert len(publisher.sent) == 1
    flags.flags[FLAG_WATCH_CHAT] = False  # the pilot's switch closes this one too
    deliver_unchecked("3", "179,90")
    assert len(publisher.sent) == 1


def test_a_replayed_update_has_one_effect(world):
    _engine, intake, api, flags, _ = world
    flags.flags[FLAG_WATCH_CHAT] = True
    poll(intake, api, text(ANA, f"/start {CODE}"))
    poll(intake, api, text(ANA, "/novo water cooler"))
    confirm = tap(ANA, api.button("ok"))
    poll(intake, api, confirm)
    calls = len(api.calls)
    asyncio.run(intake.poller.handle(confirm))  # a crash before the cursor commit replays it
    assert len(api.calls) == calls
    owner = intake.pilot.registry.find(ANA).owner
    assert len(intake.pilot.watch_chat.watches.list(owner)) == 1


def test_one_intake_per_token_and_a_real_publisher(tmp_path, world):
    engine, intake, *_ = world
    config = load_config(DEFAULT_CONFIG)

    def attach(target, **changes):
        options = {
            "token": TOKEN,
            "invite_code": CODE,
            "watch_database": tmp_path / "other.db",
            "state_dir": tmp_path,
            "flags": None,
        }
        return attach_watch_chat(target, **{**options, **changes})

    other = Engine(
        config, {"terminal": Publisher(), "telegram": Publisher()}, InMemoryOfferRepository()
    )
    with pytest.raises(ValueError, match="already has a watch-chat intake"):
        attach(other)
    with pytest.raises(ValueError, match="no Publisher"):
        attach(other, token=OTHER_TOKEN, publisher="whatsapp")
    with pytest.raises(ValueError, match="already has subscriber delivery"):
        attach(engine, token=OTHER_TOKEN)
    with pytest.raises(ValueError, match="at least 8"):
        attach(other, token=OTHER_TOKEN, invite_code="curto")
    with pytest.raises(ValueError, match="Invalid bot token"):
        attach(other, token=OTHER_TOKEN.replace(":", "/"))
    assert other.subscribers is None  # a failed attach leaves the engine as it was
    intake.close()
    second = attach(other)
    assert second.pilot.clock().tzinfo is UTC
    second.close()


def test_run_reads_until_cancelled(world):
    _, intake, api, flags, _ = world
    flags.flags[FLAG_WATCH_CHAT] = True

    async def scenario():
        task = asyncio.create_task(intake.run())
        for _ in range(5):
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert api.calls == []


class Book:
    """An address book that answers from a list, for the delivery edge cases."""

    def __init__(self, *answers, fail_block=False) -> None:
        self.answers = list(answers)
        self.blocks: list[str] = []
        self.fail_block = fail_block

    def destination(self, owner):
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    def blocked(self, owner, *, at):
        if self.fail_block:
            raise OSError("store offline")
        self.blocks.append(owner)


def _subscribed_engine(tmp_path, book, publisher):
    from uirasu.app.delivery import DeliveryQueues
    from uirasu.app.subscriber_delivery import SubscriberDelivery
    from uirasu.app.subscriber_watches import SubscriberWatches, SubscriberWatchMatcher
    from uirasu.domain.money import MARKET_BR

    store = SqliteSubscriberWatchStore(tmp_path / "book.db")
    SubscriberWatches(store, MARKET_BR).create(
        "s-00000000000000a1", {"name": "Cooler", "required_words": ["cooler"]}, request_id="r"
    )
    clock = Clock()
    engine = Engine(
        load_config(DEFAULT_CONFIG),
        {"terminal": Publisher(), "telegram": publisher},
        InMemoryOfferRepository(),
        price_history=InMemoryPriceHistoryRepository(),
        retry=RetryPolicy(delays=()),
        delivery=DeliveryQueues(1, 1, clock=lambda: clock.now, sleep=clock.sleep),
        subscribers=SubscriberDelivery(SubscriberWatchMatcher(store), address_book=book),
    )
    return engine, store


def _personal(owner="s-00000000000000a1", target="501", kind=None):
    from uirasu.domain.routing import Destination, DestinationKind

    return Destination(owner, kind or DestinationKind.PERSONAL, "telegram", target)


@pytest.mark.parametrize("case", ["third_party", "other_owner", "operator_target", "stopped"])
def test_delivery_skips_addresses_it_must_not_use(tmp_path, case):
    from uirasu.domain.routing import DestinationKind

    good = _personal()
    reserved = next(iter(load_config(DEFAULT_CONFIG).destinations)).target
    answers = {
        "third_party": [_personal(kind=DestinationKind.THIRD_PARTY)],
        "other_owner": [_personal(owner="s-00000000000000b2")],
        "operator_target": [_personal(target=reserved)],
        "stopped": [good, None],  # stopped after dispatch, before the send
    }[case]
    publisher = Publisher()
    engine, store = _subscribed_engine(tmp_path, Book(*answers), publisher)
    try:
        deliver(engine, "p1")
        assert publisher.sent == []
    finally:
        store.close()


@pytest.mark.parametrize("fail_block", [False, True])
def test_a_block_is_recorded_once_and_never_stops_the_engine(tmp_path, fail_block, caplog):
    publisher = Publisher()
    publisher.blocked = True
    book = Book(_personal(), fail_block=fail_block)
    engine, store = _subscribed_engine(tmp_path, book, publisher)
    try:
        deliver(engine, "p1")
        assert book.blocks == ([] if fail_block else ["s-00000000000000a1"])
        assert ("Could not record a block" in caplog.text) is fail_block
        assert "501" not in caplog.text
    finally:
        store.close()


def test_a_block_with_a_fixed_address_book_is_only_logged(tmp_path, caplog):
    from uirasu.app.subscriber_delivery import SubscriberDelivery
    from uirasu.app.subscriber_watches import SubscriberWatchMatcher

    caplog.set_level(logging.INFO)
    publisher = Publisher()
    publisher.blocked = True
    engine, store = _subscribed_engine(tmp_path, Book(_personal()), publisher)
    try:
        engine.subscribers = SubscriberDelivery(
            SubscriberWatchMatcher(store), {"s-00000000000000a1": _personal()}
        )
        deliver(engine, "p1")
        assert "blocked the bot" in caplog.text
    finally:
        store.close()


class FailingBook(Book):
    def destination(self, owner):
        raise OSError("registry offline")


def test_an_address_lookup_failure_never_stops_editorial_publication(tmp_path, caplog):
    publisher = Publisher()
    engine, store = _subscribed_engine(tmp_path, FailingBook(_personal()), publisher)
    try:
        deliver(engine, "p1")
        assert publisher.sent == []
        stored = engine.offers.get("example", "p1")
        assert stored is not None
        assert stored.publications  # the channel still got it
        assert "Subscriber address unavailable" in caplog.text
    finally:
        store.close()


def test_a_closed_flag_pauses_subscriber_alerts(tmp_path):
    publisher = Publisher()
    engine, store = _subscribed_engine(tmp_path, Book(_personal()), publisher)
    try:
        engine.subscribers.enabled = lambda: False
        deliver(engine, "p1")
        assert publisher.sent == []
        engine.subscribers.enabled = lambda: True
        deliver(engine, "p2")
        assert len(publisher.sent) == 1
    finally:
        store.close()


def test_a_receipt_never_keeps_the_publisher_id(tmp_path):
    class ChatIdPublisher(Publisher):
        async def publish(self, destination, message):
            await super().publish(destination, message)
            return f"{destination.target}:77"

    publisher = ChatIdPublisher()
    engine, store = _subscribed_engine(tmp_path, Book(_personal()), publisher)
    try:
        deliver(engine, "p1")
        ids = [p.publication_id for p in engine.offers.get("example", "p1").publications]
        assert any(i.startswith("sent-") for i in ids)
        assert all("501" not in i for i in ids)
    finally:
        store.close()


def test_the_intake_offers_variants_when_evidence_is_supplied(tmp_path):
    from uirasu.app.evidence_watch_chat import EvidenceWatchChat

    engine = Engine(
        load_config(DEFAULT_CONFIG),
        {"terminal": Publisher(), "telegram": Publisher()},
        InMemoryOfferRepository(),
    )
    intake = attach_watch_chat(
        engine,
        token=OTHER_TOKEN,
        invite_code=CODE,
        watch_database=tmp_path / "evidence.db",
        state_dir=tmp_path,
        flags=None,
        evidence=lambda criteria: None,
    )
    try:
        assert isinstance(intake.pilot.watch_chat, EvidenceWatchChat)
    finally:
        intake.close()
