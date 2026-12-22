"""An Offer marked personal only, through the real Engine (ADR 0111, #137).

A public niche channel, a great-deals channel, a Single-Channel Store, the owner's personal
Destinations and a subscriber, on SQLite, with restarts. All data here is invented.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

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
    SourcePolicyConfig,
    UirasuConfig,
    WatchRuleConfig,
    load_config,
)
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind, Destination, DestinationKind
from uirasu.ports.publisher import AlertMessage, MessageRejectedError
from uirasu.ports.source import NewComments, SourcePost

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
WINDOW = timedelta(hours=6)
TITLE = "SSD Example 1TB"
DOUBTFUL = "SSD corre que acaba"
URL = "https://www.amazon.com.br/dp/B0EXAMPLE9"
SHOPEE = "https://shopee.com.br/product/123/456"
PERK = "Teste gratuito para SSD"
BASE = load_config(DEFAULT_CONFIG)


def _config(**update: Any) -> UirasuConfig:
    """The example configuration plus the owner's own chat and a second public Source."""
    return BASE.model_copy(
        update={
            "destinations": (
                *BASE.destinations,
                DestinationConfig(
                    id="owner-dm", kind="personal", publisher="terminal", target="owner"
                ),
            ),
            "routing_rules": (
                *BASE.routing_rules,
                *(
                    RoutingRuleConfig(
                        market="BR", niche="*", classification=kind, destinations=("owner-dm",)
                    )
                    for kind in ("promotion", "perk")
                ),
            ),
            "sources": (
                *BASE.sources,
                SourcePolicyConfig(id="other", plugin="telegram"),
            ),
            **update,
        }
    )


CONFIG = _config()


class Recorder:
    def __init__(self) -> None:
        self.published: list[tuple[str, AlertMessage]] = []
        self.edited: list[tuple[str, AlertMessage]] = []
        self.rejects: set[str] = set()

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        if destination.id in self.rejects:
            raise MessageRejectedError(destination.id, "synthetic")
        self.published.append((destination.id, message))
        return f"msg-{len(self.published)}"

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        self.edited.append((publication_id, message))

    @property
    def reached(self) -> list[str]:
        return [name for name, _ in self.published]


class World:
    """One database file and one Publisher; every ``engine()`` is a restart."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.recorder = Recorder()
        self.connections: list[sqlite3.Connection] = []

    def engine(self, config: UirasuConfig = CONFIG, **more: Any) -> Engine:
        connection = connect(self.path)
        migrate(connection)
        self.connections.append(connection)
        return Engine(
            config,
            {"terminal": self.recorder},
            SqliteOfferRepository(connection),
            price_history=SqlitePriceHistoryRepository(connection),
            dedup=SqliteDeduplicator(connection, window=WINDOW),
            clock=lambda: T0,
            **more,
        )

    def handle(self, event: Any, config: UirasuConfig = CONFIG, **more: Any) -> Engine:
        engine = self.engine(config, **more)
        asyncio.run(engine.handle(event))
        return engine

    def observations(self) -> int:
        with sqlite3.connect(self.path) as db:
            return int(db.execute("SELECT COUNT(*) FROM price_observations").fetchone()[0])


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    made = World(tmp_path / "state.db")
    yield made
    for connection in made.connections:
        connection.close()


def post(
    post_id: str = "1",
    *,
    marked: bool = False,
    title: str | None = None,
    source: str = "example",
    minutes: float = 0,
    url: str = URL,
    price: str = "299,90",
) -> SourcePost:
    at = T0 + timedelta(minutes=minutes)
    name = title or (DOUBTFUL if marked else TITLE)
    raw = RawOffer(name, price, source, at, url=url, personal_only=marked)
    return SourcePost(source, post_id, at, raw)


def bought(post_id: str = "1", source: str = "example", minutes: float = 0) -> NewComments:
    at = T0 + timedelta(minutes=minutes)
    comments = (SourceComment(at, "comprei"), SourceComment(at, "peguei"))
    return NewComments(source, post_id, at, comments)


# ------------------------------------------------------------------ never public


@pytest.mark.parametrize("url", [URL, SHOPEE], ids=["any-store", "single-channel-store"])
def test_a_marked_offer_reaches_only_the_owner_on_every_path(world: World, url: str) -> None:
    marked = post(marked=True, url=url)
    world.handle(marked)
    world.handle(bought())  # a Great Deal after a restart: the general channel would get it
    world.handle(marked)  # a replay
    edited = asyncio.run(world.engine().add_details("example", "1", ("Resumo.",), ended=True))
    assert world.recorder.reached == ["owner-dm"]
    assert edited == 1
    assert [p for p, _ in world.recorder.edited] == ["msg-1"]
    (_, message), *_ = world.recorder.published
    assert message.title == DOUBTFUL
    assert message.warnings == ()


@pytest.mark.parametrize("url", [URL, SHOPEE], ids=["any-store", "single-channel-store"])
def test_the_same_offer_without_the_mark_is_public(world: World, url: str) -> None:
    """The control: the paths of the test above do reach the channels."""
    world.handle(post(url=url))
    world.handle(bought())
    assert "public-hardware" in world.recorder.reached
    assert ("public-general" in world.recorder.reached) is (url == URL)


def test_a_retry_after_a_failure_stays_with_the_owner(world: World) -> None:
    world.recorder.rejects = {"owner-dm"}
    world.handle(post(marked=True))
    assert world.recorder.reached == []
    world.recorder.rejects = set()
    world.handle(post(marked=True))
    assert world.recorder.reached == ["owner-dm"]


def test_a_watch_rule_on_a_channel_does_not_get_it(world: World) -> None:
    watch = WatchRuleConfig(
        id="ssd",
        name="SSD",
        market="BR",
        required_words=("ssd",),
        destinations=("public-general", "personal-resale"),
    )
    world.handle(post(marked=True), _config(watches=(watch,)))
    assert sorted(world.recorder.reached) == ["owner-dm", "personal-resale"]


def test_an_edit_does_not_follow_a_destination_that_became_public(world: World) -> None:
    world.handle(post(marked=True))
    changed = tuple(
        d.model_copy(update={"kind": "third_party"}) if d.id == "owner-dm" else d
        for d in CONFIG.destinations
    )
    engine = world.engine(_config(destinations=changed))
    assert asyncio.run(engine.add_details("example", "1", ("Resumo.",))) == 0
    assert world.recorder.edited == []
    assert any("personal only" in note for note in engine.notes)


@pytest.mark.parametrize("marked", [True, False])
def test_a_subscriber_is_not_the_owner(world: World, tmp_path: Path, marked: bool) -> None:
    store = SqliteSubscriberWatchStore(tmp_path / "watches.db")
    SubscriberWatches(store, MARKET_BR, clock=lambda: T0).create(
        "reader", {"name": "SSD", "required_words": ["ssd"]}, request_id="first"
    )
    reader = Destination("reader", DestinationKind.PERSONAL, "terminal", "reader-chat")
    subscribers = SubscriberDelivery(SubscriberWatchMatcher(store), {"reader": reader})
    now = [0.0]

    async def sleep(delay: float) -> None:
        now[0] += delay

    engine = world.engine(
        delivery=DeliveryQueues(1, 5, clock=lambda: now[0], sleep=sleep),
        subscribers=subscribers,
        retry=RetryPolicy(delays=()),
    )

    async def run() -> None:
        await engine.handle(post(marked=marked))
        await engine.handle(bought())
        await subscribers.drain()

    try:
        asyncio.run(run())
    finally:
        store.close()
    assert "owner-dm" in world.recorder.reached
    assert ("reader" in world.recorder.reached) is not marked


@pytest.mark.parametrize("marked", [True, False])
def test_a_marked_offer_never_goes_to_the_enrichment_model(world: World, marked: bool) -> None:
    submitted: list[str] = []

    class Dispatcher:
        def submit(self, engine: Engine, source: str, post_id: str, offer: object) -> None:
            submitted.append(post_id)

    world.handle(post(marked=marked), dispatcher=Dispatcher())
    assert submitted == ([] if marked else ["1"])


# ------------------------------------------------------------------ still a normal Offer


def test_the_price_and_the_resale_radar_work_as_for_any_offer(world: World) -> None:
    curated = "https://www.amazon.com.br/dp/B0EXAMPLE1"
    world.handle(post(marked=True, url=curated))
    kinds = {name: message.kind for name, message in world.recorder.published}
    assert kinds == {
        "personal-resale": AlertKind.RESALE_OPPORTUNITY,
        "owner-dm": AlertKind.PROMOTION,
    }
    assert world.observations() == 1


def test_a_doubtful_title_never_names_the_product_in_the_price_history(world: World) -> None:
    """The deal assistant (MCP) hands those names to a model."""
    engine = world.handle(post(marked=True))
    history = engine.price_history
    assert history is not None
    key = OfferNormalizer(MARKET_BR).normalize(post().offer).product_key
    unnamed = history.get_product(key)
    assert unnamed is not None
    assert unnamed.title == str(key)
    world.handle(post("2", source="other", minutes=10))
    world.handle(post("3", marked=True, minutes=400))
    named = history.get_product(key)
    assert named is not None
    assert named.title == TITLE
    assert named.last_seen == T0 + timedelta(minutes=400)


# ------------------------------------------------------------------ duplicates


def test_a_good_title_after_a_marked_one_still_reaches_the_channels(world: World) -> None:
    world.handle(post(marked=True))
    world.handle(post("2", source="other", minutes=10))
    world.handle(post("2", source="other", minutes=10))  # a replay adds nothing
    world.handle(bought("2", "other", 10))
    assert world.recorder.reached == ["owner-dm", "public-hardware", "public-general"]
    assert world.observations() == 1  # one price per window, as before


def test_the_owner_message_is_edited_with_the_good_title(world: World) -> None:
    world.handle(post(marked=True))
    world.handle(post("2", source="other", minutes=10))
    asyncio.run(world.engine().add_details("other", "2", ended=True))
    edits = {publication_id: message.title for publication_id, message in world.recorder.edited}
    assert edits == {"msg-1": TITLE, "msg-2": TITLE}


def test_the_owner_gets_the_good_one_when_the_marked_one_was_not_delivered(world: World) -> None:
    world.recorder.rejects = {"owner-dm"}
    world.handle(post(marked=True))
    world.recorder.rejects = set()
    world.handle(post("2", source="other", minutes=10))
    assert sorted(world.recorder.reached) == ["owner-dm", "public-hardware"]


def test_another_kind_of_alert_still_reaches_the_owner(world: World) -> None:
    """The good title makes it a Resale Opportunity, which the owner has not been told."""
    resale = RoutingRuleConfig(
        market="BR",
        niche="*",
        classification="resale_opportunity",
        destinations=("owner-dm",),
    )
    config = _config(routing_rules=(resale, *CONFIG.routing_rules[1:]))
    mouse = {"url": "https://www.kabum.com.br/produto/900003/mouse", "price": "60,00"}
    world.handle(post(marked=True, title="Corre que acaba", **mouse), config)
    world.handle(post("2", title="Mouse Logitech G203", source="other", **mouse), config)
    owner = [m.kind for name, m in world.recorder.published if name == "owner-dm"]
    assert owner[0] is not AlertKind.RESALE_OPPORTUNITY
    assert owner[1:] == [AlertKind.RESALE_OPPORTUNITY]


def test_a_marked_one_after_a_good_one_is_an_ordinary_duplicate(world: World) -> None:
    world.handle(post())
    before = list(world.recorder.reached)
    engine = world.handle(post("2", marked=True, source="other", minutes=10))
    assert world.recorder.reached == before
    assert engine.notes == ["other/2: duplicate offer, skipped"]


def test_a_second_marked_one_is_a_duplicate_of_the_first(world: World) -> None:
    world.handle(post(marked=True))
    world.handle(post("2", marked=True, source="other", minutes=10))
    assert world.recorder.reached == ["owner-dm"]


def test_a_marked_price_does_not_count_in_the_decision_about_its_twin(world: World) -> None:
    """Four old prices are too few for a Price Anomaly; the marked twin is not the fifth."""
    for day in range(4):
        old = post(f"old-{day}", price="999,00", minutes=(day - 6) * 1440)
        world.handle(old)
    world.recorder.published.clear()
    world.handle(post(marked=True, price="100,00"))
    world.handle(post("2", source="other", price="100,00", minutes=10))
    kinds = {message.kind for _, message in world.recorder.published}
    assert kinds == {AlertKind.PROMOTION}


def test_a_post_sent_again_never_loses_its_mark(world: World) -> None:
    world.handle(post())
    world.handle(post("2", marked=True, source="other", minutes=10))  # a duplicate, stored
    world.recorder.published.clear()
    world.handle(post("2", source="other", minutes=400))  # sent again, now without the mark
    assert world.recorder.reached == ["owner-dm"]


def test_a_stored_public_post_sent_again_with_the_mark_is_not_published(world: World) -> None:
    world.handle(post())
    world.handle(post("2", source="other", minutes=10))  # a duplicate, stored without the mark
    world.recorder.published.clear()
    engine = world.handle(post("2", marked=True, source="other", minutes=400))
    world.handle(bought("2", "other", 10))
    assert world.recorder.reached == []
    assert any("sent again as personal only" in note for note in engine.notes)


# ------------------------------------------------------------------ perks and bad data


def test_a_marked_perk_reaches_only_the_owner_and_leaves_the_channels_open(world: World) -> None:
    engine = world.engine()

    async def run() -> None:
        await engine.handle(post("1", marked=True, title=PERK, price=""))
        await engine.handle(post("2", marked=True, title=PERK, price=""))
        assert world.recorder.reached == ["owner-dm"]
        await engine.handle(post("3", title=PERK, price=""))
        await engine.handle(post("4", marked=True, title=PERK, price=""))

    asyncio.run(run())
    assert sorted(world.recorder.reached) == ["owner-dm", "public-general", "public-hardware"]


@pytest.mark.parametrize("title", [TITLE, PERK])
@pytest.mark.parametrize("mark", ["false", 1, None])
def test_a_mark_that_is_not_a_bool_is_a_malformed_post(
    world: World, title: str, mark: object
) -> None:
    good = post(title=title)
    bad = replace(good, offer=replace(good.offer, personal_only=mark))  # type: ignore[arg-type]
    with pytest.raises(MalformedPostError, match="personal_only"):
        world.handle(bad)
    assert world.recorder.reached == []


def test_a_record_written_before_the_mark_is_public(world: World) -> None:
    world.handle(post())
    with sqlite3.connect(world.path) as db:
        ((text,),) = db.execute("SELECT offer FROM offer_posts").fetchall()
        data = json.loads(text)
        assert data.pop("personal_only") is False
        db.execute("UPDATE offer_posts SET offer = ?", (json.dumps(data),))
    stored = world.engine().offers.get("example", "1")
    assert stored is not None
    assert stored.offer.personal_only is False
