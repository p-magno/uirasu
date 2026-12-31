"""A price that looks like a mistake, through the real Engine (ADR 0117, ADR 0118).

The price mark adds one line to the alerts of a Promotion. It never holds, delays, moves or removes
one, and it keeps the price out of the baseline. All data here is invented.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from uirasu.adapters.sqlite_migrations import MEMORY, connect, migrate
from uirasu.adapters.sqlite_repository import (
    SqliteDeduplicator,
    SqliteOfferRepository,
    SqlitePriceHistoryRepository,
)
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.app.delivery import DeliveryQueues
from uirasu.app.engine import Engine
from uirasu.app.log import JsonFormatter
from uirasu.app.retry import RetryPolicy
from uirasu.app.subscriber_delivery import SubscriberDelivery
from uirasu.app.subscriber_watches import SubscriberWatches, SubscriberWatchMatcher
from uirasu.config.loader import (
    GreatDealsConfig,
    PriceBugConfig,
    PriceDropConfig,
    UirasuConfig,
    load_config,
)
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.product_key import ProductKey
from uirasu.domain.routing import AlertKind, Destination, DestinationKind
from uirasu.ports.price_history import PriceObservation
from uirasu.ports.publisher import AlertMessage
from uirasu.ports.source import NewComments, SourcePost

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
DAY = timedelta(days=1)
URL = "https://www.amazon.com.br/dp/B0EXAMPLE9"
CURATED = "https://www.amazon.com.br/dp/B0EXAMPLE1"
VIDEO_CARD = "Placa de Vídeo Example 8GB"
BUG_CARD = f"BUG {VIDEO_CARD}"
WARNING = (
    "Possível bug de preço: pode ser erro do anúncio, ou a loja pode cancelar e devolver o valor. "
    "Confira no site."
)
RECEIPT = "Só revenda depois que o produto chegar fisicamente."
BASE = load_config(DEFAULT_CONFIG)
PLAIN: dict[str, Any] = {"extreme_discount_percent": "90", "signals": ("bug",)}
CEILING = {
    "store_max_price": {"amazon": "5.00"},
    "expensive_product_types": ("placa de vídeo",),
}
HISTORY = {"history": {"min_samples": 3, "lookback_days": 60, "max_spread": "1.5"}}
OFF: dict[str, Any] = {"anomaly": None, "great_deals": None}  # no other rule reads the history


def config(*rules: dict[str, Any], **update: Any) -> UirasuConfig:
    keys = PLAIN | {k: v for rule in rules for k, v in rule.items()}
    return BASE.model_copy(update={"price_bug": PriceBugConfig(**keys), **update})


class Recorder:
    def __init__(self) -> None:
        self.published: list[tuple[str, AlertMessage]] = []
        self.edited: list[AlertMessage] = []

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        self.published.append((destination.id, message))
        return f"msg-{len(self.published)}"

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        self.edited.append(message)

    def reached(self) -> list[tuple[str, AlertKind]]:
        return [(name, message.kind) for name, message in self.published]


class History(SqlitePriceHistoryRepository):
    """The real price history, which notes its reads; those longer than ``fails_after`` fail."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)
        self.reads: list[timedelta] = []
        self.fails_after: timedelta | None = None

    def clean_observations(
        self, product_key: ProductKey, currency: str, *, since: datetime | None = None
    ) -> tuple[PriceObservation, ...]:
        assert since is not None
        self.reads.append(T0 - since)
        if self.fails_after is not None and T0 - since > self.fails_after:
            raise sqlite3.OperationalError(f"disk I/O error at {product_key}")
        return super().clean_observations(product_key, currency, since=since)

    def long_reads(self) -> list[int]:
        """The reads of a rule, in days; the deduplicator's own look back only a few hours."""
        return [read.days for read in self.reads if read > DAY]


class World:
    """One database and one Publisher; every ``engine()`` is a restart."""

    def __init__(self, settings: UirasuConfig) -> None:
        self.settings = settings
        self.connection = connect(MEMORY)
        migrate(self.connection)
        self.recorder = Recorder()
        self.history = History(self.connection)

    def engine(self, **more: Any) -> Engine:
        return Engine(
            self.settings,
            {"terminal": self.recorder},
            SqliteOfferRepository(self.connection),
            price_history=self.history,
            dedup=SqliteDeduplicator(self.connection, window=timedelta(hours=6)),
            clock=lambda: T0,
            **more,
        )

    def handle(self, event: Any) -> Engine:
        engine = self.engine()
        asyncio.run(engine.handle(event))
        return engine

    def seed(self, *prices: str, url: str = URL) -> None:
        """Earlier prices, one a day, the last one yesterday."""
        key = OfferNormalizer(MARKET_BR).normalize(raw(url=url)).product_key
        self.history.upsert_product(key, "seeded", MARKET_BR, T0 - 100 * DAY)
        for days, price in enumerate(reversed(prices), start=1):
            amount = Money(Decimal(price), "BRL")
            self.history.record(PriceObservation(key, amount, T0 - days * DAY, "other"))

    def flags(self) -> list[int]:
        rows = self.connection.execute(
            "SELECT exclude_from_baseline FROM price_observations WHERE source = 'example'"
        )
        return [flag for (flag,) in rows]


def raw(
    title: str = VIDEO_CARD, price: str = "4,90", *, url: str | None = URL, comparable: bool = True
) -> RawOffer:
    return RawOffer(title, price, "example", T0, url=url, price_comparable=comparable)


def post(title: str = VIDEO_CARD, price: str = "4,90", **more: Any) -> SourcePost:
    return SourcePost("example", "1", T0, raw(title, price, **more))


STEADY = ("1990.00", "2000.00", "2010.00")


@pytest.mark.parametrize("rules", [(CEILING,), (HISTORY,), (CEILING, HISTORY)])
@pytest.mark.parametrize("bought", [False, True], ids=["ordinary", "great-deal"])
def test_the_mark_adds_one_line_and_changes_nothing_else(
    rules: tuple[dict[str, Any], ...], bought: bool
) -> None:
    plain, marked = World(config()), World(config(*rules))
    for world in (plain, marked):
        world.seed(*STEADY)
        world.handle(post())
        if bought:
            words = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
            world.handle(NewComments("example", "1", T0, words))
    assert marked.recorder.reached() == [
        ("public-hardware", AlertKind.PROMOTION),
        *([("public-general", AlertKind.PROMOTION)] if bought else []),
    ]
    assert {m.warnings for _, m in marked.recorder.published} == {(WARNING,)}
    unmarked = [(name, replace(m, warnings=())) for name, m in marked.recorder.published]
    assert unmarked == plain.recorder.published
    assert (plain.flags(), marked.flags()) == ([0], [1])  # a marked price enters no baseline


def test_the_anomaly_radar_keeps_running_and_carries_the_warning() -> None:
    plain, marked = World(config()), World(config(CEILING, HISTORY))
    for world in (plain, marked):
        world.seed(*STEADY, *STEADY)
        world.handle(post())
    assert marked.recorder.reached() == [
        ("personal-resale", AlertKind.RESALE_OPPORTUNITY),
        ("public-hardware", AlertKind.PROMOTION),
    ]
    assert marked.recorder.reached() == plain.recorder.reached()
    assert [m.warnings for _, m in marked.recorder.published] == [(WARNING, RECEIPT), (WARNING,)]
    assert [m.warnings for _, m in plain.recorder.published] == [(RECEIPT,), ()]


def test_a_curated_item_never_takes_the_anomaly_path_even_when_its_history_is_read() -> None:
    world = World(config(HISTORY))
    world.seed(*["900.00"] * 6, url=CURATED)
    # Half its median, but with no margin over its own resale price: not an opportunity.
    world.handle(post("SSD Kingston NV2 1TB", "450,00", url=CURATED))
    assert world.recorder.reached() == [("public-hardware", AlertKind.PROMOTION)]


@pytest.mark.parametrize(
    "changes",
    [
        {"comparable": False},
        {"url": None},
        {"price": "200,01"},
    ],
    ids=["not-comparable", "no-native-key", "less-than-90-percent"],
)
def test_the_usual_price_leaves_the_offer_alone(changes: dict[str, Any]) -> None:
    world = World(config(HISTORY))
    world.seed(*STEADY, url=changes.get("url", URL))
    world.handle(post(**{"price": "200,00", **changes}))
    assert [m.warnings for _, m in world.recorder.published] in ([()], [])
    assert world.flags() == [0]


def test_the_usual_price_marks_exactly_ninety_percent() -> None:
    world = World(config(HISTORY))
    world.seed(*STEADY)
    world.handle(post(price="200,00"))
    assert [m.warnings for _, m in world.recorder.published] == [(WARNING,)]


def price_drop(days: int) -> GreatDealsConfig:
    drop = PriceDropConfig(min_drop_percent=Decimal(25), min_samples=3, lookback_days=days)
    return GreatDealsConfig(price_drop=drop)


@pytest.mark.parametrize(
    ("offered", "days"),
    [
        ({}, [90, 120]),  # the radar, then the price drop
        ({"title": BUG_CARD}, [120]),  # the word decides: the radar never looks at it
        ({"title": "SSD Kingston NV2 1TB", "url": CURATED}, [120]),
        ({"comparable": False}, [90, 120]),
    ],
    ids=["ordinary", "bug", "curated", "not-comparable"],
)
@pytest.mark.parametrize("rules", [(), (CEILING,), (HISTORY,)], ids=["off", "ceiling", "usual"])
def test_the_history_is_read_only_when_and_as_far_as_a_rule_needs(
    rules: tuple[dict[str, Any], ...], offered: dict[str, Any], days: list[int]
) -> None:
    """Without the usual price, the reads of the radar and of the price drop, and no other."""
    world = World(config(*rules, great_deals=price_drop(120)))
    world.handle(post(**{"price": "1500,00", **offered}))
    compared = rules == (HISTORY,) and offered.get("comparable", True) and "BUG" not in str(offered)
    # A compared Offer shares one read, as long as the longest window, among every rule.
    assert world.history.long_reads() == ([120] if compared else days)


def test_the_shared_read_serves_the_radar_the_price_drop_and_the_usual_price() -> None:
    world = World(config(HISTORY, great_deals=price_drop(120)))
    world.seed(*STEADY, *STEADY)
    world.handle(post())
    assert world.history.long_reads() == [120]
    assert world.recorder.reached() == [
        ("personal-resale", AlertKind.RESALE_OPPORTUNITY),  # the radar
        ("public-hardware", AlertKind.PROMOTION),
        ("public-general", AlertKind.PROMOTION),  # the price drop
    ]
    assert all(WARNING in m.warnings for _, m in world.recorder.published)


def test_each_rule_reads_only_its_own_window() -> None:
    world = World(config(HISTORY, great_deals=price_drop(2)))
    world.seed(*STEADY)  # three days: one more than the price drop looks at
    world.handle(post())
    assert world.recorder.reached() == [("public-hardware", AlertKind.PROMOTION)]
    assert world.recorder.published[0][1].warnings == (WARNING,)


@pytest.mark.parametrize("offered", [{"comparable": False}, {"title": BUG_CARD}])
def test_without_a_rule_that_asks_the_history_is_not_read(offered: dict[str, Any]) -> None:
    world = World(config(HISTORY, **OFF))
    world.seed(*STEADY)
    world.handle(post(**offered))
    assert world.history.long_reads() == []


@pytest.mark.parametrize("title", [VIDEO_CARD, BUG_CARD], ids=["plain", "bug"])
@pytest.mark.parametrize("rules", [(), (CEILING, HISTORY)], ids=["off", "on"])
@pytest.mark.parametrize(
    ("readers", "stopped"),
    [
        (OFF, []),
        ({"great_deals": None}, [VIDEO_CARD]),  # the radar never reads for the word "bug"
        ({"anomaly": None, "great_deals": price_drop(120)}, [VIDEO_CARD, BUG_CARD]),
    ],
    ids=["no-reader", "radar", "price-drop"],
)
def test_a_failed_long_read_stops_only_what_it_stopped_before_the_warning(
    readers: dict[str, Any], stopped: list[str], rules: tuple[dict[str, Any], ...], title: str
) -> None:
    """Only the short reads work. The two keys never add a post to the ones that stop."""
    world, healthy = World(config(*rules, **readers)), World(config(*rules, **readers))
    for each in (world, healthy):
        each.seed(*STEADY)
    world.history.fails_after = DAY
    if title in stopped:
        with pytest.raises(sqlite3.OperationalError):
            world.handle(post(title))
        assert world.recorder.published == []
        world.history.fails_after = None  # the Source sends it again
    world.handle(post(title))
    healthy.handle(post(title))
    assert world.recorder.published == healthy.recorder.published != []
    assert world.flags() == healthy.flags()


def test_a_failed_read_of_the_price_drop_comes_after_the_price_is_recorded() -> None:
    world = World(config(anomaly=None, great_deals=price_drop(120)))
    world.history.fails_after = DAY
    with pytest.raises(sqlite3.OperationalError):
        world.handle(post())
    assert world.flags() == [0]


@pytest.mark.parametrize("readers", [OFF, {}], ids=["only-the-warning", "with-the-radar"])
def test_when_only_the_warning_cannot_read_the_offer_goes_out_without_it(
    readers: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    """The warning never holds a post (ADR 0117): a line in the log, with nothing of the post."""
    longer = {"history": HISTORY["history"] | {"lookback_days": 365}}
    plain, marked = World(config(**readers)), World(config(longer, **readers))
    for world in (plain, marked):
        world.seed(*STEADY, *STEADY)
        world.history.fails_after = 100 * DAY  # the 90 days of the radar still work
    with caplog.at_level(logging.WARNING, logger="uirasu.engine"):
        for world in (plain, marked):
            world.handle(post(price="200,00"))
    assert marked.recorder.published == plain.recorder.published != []
    assert marked.flags() == plain.flags() == [0]
    (line,) = [r for r in caplog.records if r.name == "uirasu.engine"]
    logged = json.loads(JsonFormatter().format(line))
    assert set(logged) == {"time", "level", "logger", "message", "error"}
    assert logged["error"] == "OperationalError"
    assert not any(said in str(logged) for said in ("Placa", "B0EXAMPLE9", "200", "example"))


def test_an_edit_after_a_restart_keeps_the_warning() -> None:
    world = World(config(HISTORY))
    world.seed(*STEADY)
    world.handle(post())
    assert asyncio.run(world.engine().add_details("example", "1", ("Resumo.",))) == 1
    assert [m.warnings for m in world.recorder.edited] == [(WARNING,)]
    assert world.recorder.edited[0].kind is AlertKind.PROMOTION


def test_the_section_needs_a_price_history() -> None:
    with pytest.raises(ValueError, match=r"\[price_bug\.history\] reads the price history"):
        Engine(config(HISTORY), {"terminal": Recorder()}, World(config()).engine().offers)


@pytest.mark.parametrize("title", [VIDEO_CARD, BUG_CARD], ids=["price", "word"])
def test_a_subscriber_reads_the_same_warning_as_the_channel(tmp_path: Path, title: str) -> None:
    store = SqliteSubscriberWatchStore(tmp_path / "watches.db")
    SubscriberWatches(store, MARKET_BR, clock=lambda: T0).create(
        "reader", {"name": "Placa", "required_words": ["placa"]}, request_id="first"
    )
    reader = Destination("reader", DestinationKind.PERSONAL, "terminal", "reader-chat")
    subscribers = SubscriberDelivery(SubscriberWatchMatcher(store), {"reader": reader})
    now = [0.0]

    async def sleep(delay: float) -> None:
        now[0] += delay

    world = World(config(CEILING))
    engine = world.engine(
        delivery=DeliveryQueues(1, 5, clock=lambda: now[0], sleep=sleep),
        subscribers=subscribers,
        retry=RetryPolicy(delays=()),
    )

    async def run() -> None:
        await engine.handle(post(title))
        await subscribers.drain()

    try:
        asyncio.run(run())
    finally:
        store.close()
    warnings = {name: message.warnings for name, message in world.recorder.published}
    assert warnings["reader"] == (WARNING,)
    if title == VIDEO_CARD:
        assert warnings["public-hardware"] == (WARNING,)
    else:
        assert warnings["public-general"] == (WARNING, RECEIPT)


def test_what_the_source_said_never_leaves_the_engine() -> None:
    """``price_comparable`` is stored with the post and appears in no message."""
    world = World(config())
    world.handle(post())
    ((stored,),) = world.connection.execute("SELECT offer FROM offer_posts").fetchall()
    assert json.loads(stored)["price_comparable"] is True
    assert "comparable" not in repr(world.recorder.published)
