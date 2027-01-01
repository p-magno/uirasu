"""A post whose store link was not opened, through the real Engine (ADR 0116).

It may reach nothing but a subscriber's own price alert: every other way out of the engine is
closed here with a port that fails, and then checked again on real files. All data is invented.
"""

from __future__ import annotations

import asyncio
import itertools
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.offer_outbox_publisher import OfferOutboxPublisher
from uirasu.adapters.sqlite_migrations import connect, migrate
from uirasu.adapters.sqlite_repository import (
    SqliteDeduplicator,
    SqliteOfferRepository,
    SqlitePriceHistoryRepository,
)
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.app.delivery import DeliveryQueues
from uirasu.app.engine import Engine, MalformedPostError
from uirasu.app.retry import RetryPolicy
from uirasu.app.subscriber_delivery import SubscriberDelivery
from uirasu.app.subscriber_watches import SubscriberWatches, SubscriberWatchMatcher
from uirasu.config.loader import (
    DestinationConfig,
    RoutingRuleConfig,
    WatchRuleConfig,
    load_config,
)
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind, Destination, DestinationKind
from uirasu.formatting.texts_pt_br import PT_BR
from uirasu.ports.publisher import AlertMessage, RecipientBlockedError
from uirasu.ports.source import NewComments, SourcePost, UncheckedPost

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
WINDOW = timedelta(hours=6)
TITLE = "SSD Acme Nimbus 1TB"
CHECKED_URL = "https://www.amazon.com.br/dp/B0EXAMPLE9"
UNCHECKED = "Produto não conferido na loja: confira o modelo e o vendedor antes de pagar."
OUTLETS = ("public-general", "public-hardware", "personal-resale", "storefront")


def _config() -> Any:
    """Every classification of every niche goes to every Destination, the storefront included."""
    base = load_config(DEFAULT_CONFIG)
    storefront = DestinationConfig(
        id="storefront", kind="third_party", publisher="offer_outbox", target="offers.jsonl"
    )
    return base.model_copy(
        update={
            "destinations": (*base.destinations, storefront),
            "routing_rules": tuple(
                RoutingRuleConfig(market="BR", niche="*", classification=kind, destinations=OUTLETS)
                for kind in ("promotion", "possible_price_bug", "perk")
            ),
            "watches": (
                WatchRuleConfig(
                    id="ssd",
                    name="SSD",
                    market="BR",
                    required_words=("ssd",),
                    destinations=OUTLETS[:2],
                ),
            ),
        }
    )


CONFIG = _config()


class Forbidden:
    """A port nobody may touch: it records every use, since a delivery task swallows errors."""

    def __init__(self, name: str, uses: list[str]) -> None:
        self._name, self._uses = name, uses

    def __getattr__(self, attribute: str) -> Any:
        self._uses.append(f"{self._name}.{attribute}")
        raise AssertionError(f"{self._name}.{attribute} was used")


def forbid_everything_else(engine: Engine) -> list[str]:
    """Close every way out of ``engine`` except its Publishers and subscribers."""
    uses: list[str] = []
    ports = ("offers", "price_history", "coupons", "dispatcher", "affiliator", "telemetry")
    for name in (*ports, "_dedup"):
        assert hasattr(engine, name)
        setattr(engine, name, Forbidden(name, uses))
    return uses


def unchecked(
    post_id: str = "42", *, title: str = TITLE, price: str = "299,90", public: bool = True, **more
) -> UncheckedPost:
    raw = RawOffer(title, price, "example", T0, store="mercado_livre", **more)
    url = f"https://t.me/canal_exemplo/{post_id}" if public else None
    return UncheckedPost("example", post_id, T0, raw, url)


def checked(post_id: str = "77", *, title: str = TITLE, price: str = "299,90") -> SourcePost:
    raw = RawOffer(title, price, "example", T0, url=CHECKED_URL)
    return SourcePost("example", post_id, T0, raw)


class Recorder:
    def __init__(self) -> None:
        self.published: list[tuple[str, AlertMessage]] = []
        self.on_publish: Callable[[], None] = lambda: None

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        self.on_publish()
        self.published.append((destination.id, message))
        return f"msg-{len(self.published)}"

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        raise AssertionError("nothing here may be edited")

    def of(self, reader: str) -> list[AlertMessage]:
        return [message for name, message in self.published if name == reader]


class Submitted(list):
    """The enrichment queue: what would be read by the language model."""

    def submit(self, engine: Engine, source: str, post_id: str, offer: object) -> None:
        self.append(post_id)


class World:
    """One engine with every way out, two subscribers and a clock the test moves."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.now = T0
        self.open = True
        self.recorder = Recorder()
        self.model = Submitted()
        self.store = SqliteSubscriberWatchStore(path / "watches.db")
        ticks = itertools.count()  # "ana" is created first, so is always told first
        self.watches = SubscriberWatches(
            self.store, MARKET_BR, clock=lambda: T0 + timedelta(seconds=next(ticks))
        )
        for reader in ("ana", "bia"):
            self.watches.create(
                reader,
                {"name": "SSD", "required_words": ["ssd"], "max_price": "300"},
                request_id="first",
            )
        self.connection = connect(path / "state.db")
        migrate(self.connection)
        self.queue_now = 0.0
        self.restart()

    def restart(self, **delivery: Any) -> None:
        readers = {
            name: Destination(name, DestinationKind.PERSONAL, "terminal", f"{name}-chat")
            for name in ("ana", "bia")
        }
        options = {"unchecked": lambda: self.open, **delivery}
        self.subscribers = SubscriberDelivery(
            SubscriberWatchMatcher(self.store), readers, **options
        )
        self.engine = Engine(
            CONFIG,
            {
                "terminal": self.recorder,
                "offer_outbox": OfferOutboxPublisher(self.path, clock=lambda: self.now),
            },
            SqliteOfferRepository(self.connection),
            price_history=SqlitePriceHistoryRepository(self.connection),
            dedup=SqliteDeduplicator(self.connection, window=WINDOW),
            clock=lambda: self.now,
            delivery=DeliveryQueues(1, 5, clock=lambda: self.queue_now, sleep=self._sleep),
            subscribers=self.subscribers,
            retry=RetryPolicy(delays=(), attempts=1),
            dispatcher=self.model,  # type: ignore[arg-type]
        )

    async def _sleep(self, delay: float) -> None:
        self.queue_now += delay
        await asyncio.sleep(0)

    def handle(self, *events: Any, together: bool = False) -> None:
        async def run() -> None:
            for event in events:
                await self.engine.handle(event)
                if not together:
                    await self.subscribers.drain()
            await self.subscribers.drain()

        asyncio.run(run())

    def stored(self) -> list[str]:
        """Everything the engine's database holds, without the random ids."""
        dump = re.sub(r"outbox-[0-9a-f]{32}", "outbox-id", "\n".join(self.connection.iterdump()))
        for reader in ("ana", "bia"):
            for watch in self.watches.list(reader):
                dump = dump.replace(watch.id, reader)
        return dump.splitlines()

    def remembered(self) -> dict[str, int]:
        """How many alerts the memory of "already told" holds for each subscriber."""
        return {owner: len(told) for owner, told in self.subscribers._told.items()}

    @property
    def outbox(self) -> Path:
        return self.path / "offers.jsonl"

    @property
    def reached(self) -> list[str]:
        return [name for name, _ in self.recorder.published]


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    made = World(tmp_path)
    yield made
    made.connection.close()
    made.store.close()


# ------------------------------------------------------------------ only the personal alert


def test_it_reaches_the_subscribers_and_touches_nothing_else(world: World) -> None:
    uses = forbid_everything_else(world.engine)
    world.handle(unchecked())
    assert world.reached == ["ana", "bia"]
    assert uses == []
    assert world.engine.notes == []
    assert not world.outbox.exists()
    message = world.recorder.of("ana")[0]
    assert (message.kind, message.title, message.price) == (
        AlertKind.WATCH_MATCH,
        TITLE,
        "R$ 299,90",
    )
    assert message.link is None
    assert message.warnings == (UNCHECKED,)
    assert message.details == (
        "Alerta: SSD (até R$ 300,00)",
        "Post no grupo: https://t.me/canal_exemplo/42",
    )


def test_every_way_out_is_open_for_a_checked_post(world: World) -> None:
    """The control of the tests around it: the same product with a link does reach them all."""
    before = world.stored()
    world.handle(checked())
    assert set(world.reached) == {*OUTLETS[:3], "ana", "bia"}
    assert world.outbox.exists()
    assert world.model == ["77"]
    assert world.stored() != before


def test_nothing_of_it_is_written_and_nothing_comes_later(world: World) -> None:
    before = world.stored()
    comments = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
    world.handle(unchecked(), NewComments("example", "42", T0, comments), unchecked())
    assert world.reached == ["ana", "bia"]
    assert world.stored() == before
    assert (world.outbox.exists(), world.model) == (False, [])
    with pytest.raises(LookupError, match="never handled"):
        asyncio.run(world.engine.add_details("example", "42", ("x",), ended=False))


def test_the_same_product_with_a_link_is_still_new_to_the_channels(world: World) -> None:
    world.handle(unchecked())
    world.recorder.published.clear()
    world.handle(checked())
    assert set(world.reached) >= set(OUTLETS[:3])
    assert world.outbox.exists()
    observations = world.connection.execute("SELECT COUNT(*) FROM price_observations").fetchone()
    assert observations[0] == 1


@pytest.mark.parametrize(
    "event",
    [
        unchecked(personal_only=True),  # a doubtful title is only for the owner (ADR 0111)
        unchecked(title="SSD teste gratuito"),  # a Perk is not a priced product
        unchecked(title="Mouse Acme 1000 DPI"),
        unchecked(price="300,01"),
    ],
    ids=["doubtful title", "perk", "another product", "above the ceiling"],
)
def test_who_gets_no_alert(world: World, event: UncheckedPost) -> None:
    uses = forbid_everything_else(world.engine)
    world.handle(event)
    assert (world.reached, uses) == ([], [])


@pytest.mark.parametrize(("niche", "told"), [("hardware", 2), ("fashion", 1)])
def test_the_niche_of_the_watch_is_respected(world: World, niche: str, told: int) -> None:
    fields = {"name": "Só nicho", "required_words": ["nimbus"], "niches": [niche]}
    watch = world.watches.list("bia")[0]
    world.watches.pause("bia", watch.id, expected_revision=watch.revision)
    world.watches.create("bia", fields, request_id="second")
    world.handle(unchecked())
    assert len(world.reached) == told
    assert world.recorder.of("ana")[0].niche == "#hardware"


def test_a_private_channel_has_no_address_so_nobody_is_told(world: World) -> None:
    world.handle(unchecked(public=False))
    assert world.reached == []
    assert world.engine.notes == ["example/42: unchecked post of a private channel, not alerted"]
    world.handle(unchecked("43", title="Mouse Acme 1000 DPI", public=False))
    assert len(world.engine.notes) == 1  # nobody was waiting for that one


def test_a_text_without_a_product_name_is_a_malformed_post(world: World) -> None:
    with pytest.raises(MalformedPostError):
        world.handle(unchecked(title="Oferta imperdível"))


def test_a_possible_price_bug_is_told(world: World) -> None:
    world.handle(unchecked(title=f"{TITLE} promobug"))
    assert world.recorder.of("ana")[0].warnings == (
        PT_BR["price_bug_warning"],
        UNCHECKED,
    )


# ------------------------------------------------------------------ the switch


def _broken() -> bool:
    raise RuntimeError("flags unavailable")


@pytest.mark.parametrize(
    "delivery",
    [
        {"unchecked": None},  # not wired: off, unlike the switch of the pilot
        {"unchecked": lambda: False},
        {"unchecked": _broken},
        {"unchecked": lambda: True, "enabled": lambda: False},
    ],
    ids=["not wired", "off", "unreadable", "pilot off"],
)
def test_switched_off_everything_is_as_before(world: World, delivery: dict[str, Any]) -> None:
    world.restart(**delivery)
    uses = forbid_everything_else(world.engine)
    # Not even read: a malformed one goes by in silence.
    world.handle(unchecked(), unchecked("43", public=False), unchecked("44", title="Oferta"))
    assert (world.reached, uses, world.engine.notes) == ([], [], [])


def test_switched_off_the_checked_posts_give_the_same_messages(tmp_path: Path) -> None:
    results = []
    for name, extra in (("without", ()), ("with", (unchecked(), unchecked("43", price="250")))):
        (tmp_path / name).mkdir()
        world = World(tmp_path / name)
        world.open = False
        world.handle(*extra, checked(), *extra, checked("78"))
        results.append((world.recorder.published, world.engine.notes, world.stored(), world.model))
        world.connection.close()
        world.store.close()
    assert results[0] == results[1]
    assert results[0][0]


def test_an_engine_without_subscribers_does_nothing_with_it() -> None:
    recorder = Recorder()
    engine = Engine(load_config(DEFAULT_CONFIG), {"terminal": recorder}, InMemoryOfferRepository())
    uses = forbid_everything_else(engine)
    asyncio.run(engine.handle(unchecked()))
    assert (recorder.published, uses, engine.notes) == ([], [], [])


@pytest.mark.parametrize("change", ["switch", "watch"])
def test_a_change_while_the_alert_waits_in_the_queue_stops_it(world: World, change: str) -> None:
    def stop() -> None:
        world.open = change != "switch"
        for watch in world.watches.list("bia"):
            if change == "watch":
                world.watches.pause("bia", watch.id, expected_revision=watch.revision)

    world.recorder.on_publish = stop  # "ana" is told first, while "bia" still waits
    world.handle(unchecked())
    assert world.reached == ["ana"]


# ------------------------------------------------------------------ the same deal once


def test_the_same_deal_in_several_groups_is_one_alert(world: World) -> None:
    longer = f"{TITLE} NVMe leitura 5000MB/s"
    world.handle(unchecked(), unchecked("43"), unchecked("44", title=longer, price="299"))
    assert world.reached == ["ana", "bia"]


def test_two_groups_at_the_same_moment_are_one_alert(world: World) -> None:
    world.handle(unchecked(), unchecked("43"), together=True)
    assert world.reached == ["ana", "bia"]


def test_the_same_post_twice_at_the_same_moment_is_one_alert(world: World) -> None:
    world.handle(unchecked(), unchecked(), together=True)
    assert world.reached == ["ana", "bia"]


def test_the_ordinary_alert_still_needs_a_link(world: World) -> None:
    """Only ``dispatch_unchecked`` may tell somebody about an Offer without a checked link."""
    offer = OfferNormalizer(MARKET_BR).normalize(unchecked().offer)

    async def run() -> None:
        world.subscribers.dispatch(
            world.engine, "example", "42", offer, "hardware", False, set(), lambda: ()
        )
        await world.subscribers.drain()

    asyncio.run(run())
    assert world.reached == []


def test_another_price_or_model_is_another_alert(world: World) -> None:
    world.handle(unchecked(), unchecked("43", price="279"), unchecked("44", title="SSD Zeta 2TB"))
    assert len(world.recorder.of("ana")) == 3


@pytest.mark.parametrize(("later", "alerts"), [(WINDOW - timedelta(seconds=1), 1), (WINDOW, 2)])
def test_the_memory_lasts_six_hours(world: World, later: timedelta, alerts: int) -> None:
    world.handle(unchecked())
    world.now += later
    world.handle(unchecked("43"))
    assert len(world.recorder.of("ana")) == alerts


def test_a_skipped_repeat_does_not_extend_the_six_hours(world: World) -> None:
    world.handle(unchecked())
    world.now += timedelta(hours=4)
    world.handle(unchecked("43"))
    world.now += timedelta(hours=4)
    world.handle(unchecked("44"))
    assert len(world.recorder.of("ana")) == 2


def test_after_a_restart_the_alert_may_repeat(world: World) -> None:
    world.handle(unchecked())
    world.restart()
    world.handle(unchecked("43"))
    assert len(world.recorder.of("ana")) == 2


def test_another_deal_in_between_does_not_erase_the_memory(world: World) -> None:
    other = unchecked("43", title="SSD Zeta 2TB")
    world.handle(unchecked(), other, unchecked("44"), other)
    assert len(world.recorder.of("ana")) == 2


def test_what_one_subscriber_was_told_does_not_silence_another(world: World) -> None:
    bia = world.watches.list("bia")[0]
    paused = world.watches.pause("bia", bia.id, expected_revision=bia.revision)
    world.handle(unchecked())
    world.watches.resume("bia", bia.id, expected_revision=paused.revision)
    world.handle(unchecked("43"))
    assert world.reached == ["ana", "bia"]


@pytest.mark.parametrize("error", [ConnectionError(), RecipientBlockedError("ana")])
def test_an_alert_that_failed_does_not_silence_the_next_group(
    world: World, error: Exception
) -> None:
    def fail() -> None:
        raise error

    world.recorder.on_publish = fail
    world.handle(unchecked())
    assert world.reached == []
    world.recorder.on_publish = lambda: None
    world.handle(unchecked("43"))
    assert world.reached == ["ana", "bia"]


def test_after_the_checked_alert_the_unchecked_one_is_not_sent(world: World) -> None:
    world.handle(checked(), unchecked())
    assert len(world.recorder.of("ana")) == 1
    assert world.recorder.of("ana")[0].link == CHECKED_URL


def test_the_checked_alert_goes_out_even_after_the_unchecked_one(world: World) -> None:
    world.handle(unchecked(), checked())
    assert [message.link for message in world.recorder.of("ana")] == [None, CHECKED_URL]


def test_the_same_post_with_and_without_a_checked_link_at_once(world: World) -> None:
    """The two alerts of one post are two deliveries: the checked one is never dropped."""
    event = checked("42")
    world.handle(unchecked(), event, together=True)
    assert CHECKED_URL in [message.link for message in world.recorder.of("ana")]


def test_the_memory_does_not_grow_for_ever(world: World) -> None:
    for hour in range(3):
        world.now = T0 + hour * WINDOW
        world.handle(unchecked(str(hour + 1), title=f"SSD Acme Modelo{hour} 1TB"))
    assert len(world.recorder.of("ana")) == 3
    assert world.remembered() == {"ana": 1, "bia": 1}


def test_who_gets_no_more_alerts_leaves_the_memory(world: World) -> None:
    """A paused watch or a blocked bot: the alerts of the others clean what expired."""
    world.handle(unchecked())
    world.now += timedelta(hours=1)
    watch = world.watches.list("bia")[0]
    world.watches.pause("bia", watch.id, expected_revision=watch.revision)
    world.handle(unchecked("43", price="279"))
    assert world.remembered() == {"ana": 2, "bia": 1}
    world.now = T0 + WINDOW
    world.handle(checked("78", price="289"))  # a checked alert cleans it too
    assert world.remembered() == {"ana": 2}


def test_switched_off_nothing_is_remembered(world: World) -> None:
    """So after the switch opens, one alert may repeat a checked one sent before (ADR 0116)."""
    world.open = False
    world.handle(checked())
    assert world.remembered() == {}
    world.open = True
    world.handle(unchecked())
    assert [message.link for message in world.recorder.of("ana")] == [CHECKED_URL, None]
    assert world.remembered() == {"ana": 1, "bia": 1}


def test_a_known_repeat_does_not_take_a_place_in_the_queue(world: World) -> None:
    world.handle(unchecked())
    before = world.queue_now
    world.handle(*(unchecked(str(number)) for number in range(43, 48)))
    assert world.queue_now == before
    world.handle(unchecked("48", price="279"))
    assert len(world.recorder.of("ana")) == 2
    assert world.queue_now - before <= 6  # one wait for each person, not one for each repeat


def test_each_alert_leaves_one_line_in_the_log(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    world.handle(unchecked(), unchecked("43"))
    sent = [vars(r) for r in caplog.records if r.getMessage() == "unchecked alert sent"]
    assert [(line["source"], line["post_id"]) for line in sent] == [("example", "42")] * 2


def test_no_text_of_the_post_goes_to_the_logs(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    world.handle(unchecked(), unchecked("43"), unchecked("44", public=False))
    seen = " ".join(str(vars(record)) for record in caplog.records)
    assert TITLE not in seen
    assert "canal_exemplo" not in seen
