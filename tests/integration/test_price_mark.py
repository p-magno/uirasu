"""A price that looks like a mistake, through the real Engine (ADR 0117, ADR 0118).

The price mark adds one line to the alerts of a Promotion. It never holds, delays, moves or removes
one, and it keeps the price out of the baseline. All data here is invented.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sqlite3
from collections.abc import AsyncIterator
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
from uirasu.app.runner import run_once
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
from uirasu.ports.source import NewComments, SourceEvent, SourcePost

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
        self.down = False

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        if self.down:
            raise ConnectionError("the publisher is down")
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
        self.broken: set[str] = set()  # other operations that fail

    def clean_observations(
        self, product_key: ProductKey, currency: str, *, since: datetime | None = None
    ) -> tuple[PriceObservation, ...]:
        assert since is not None
        self.reads.append(T0 - since)
        if self.fails_after is not None and T0 - since > self.fails_after:
            raise sqlite3.OperationalError(f"disk I/O error at {product_key}")
        return super().clean_observations(product_key, currency, since=since)

    def is_excluded(self, observation: PriceObservation) -> bool:
        if "is_excluded" in self.broken:
            raise sqlite3.OperationalError(f"disk I/O error at {observation.product_key}")
        return super().is_excluded(observation)

    def record(self, observation: PriceObservation) -> bool:
        if "record" in self.broken:
            raise sqlite3.OperationalError(f"disk I/O error at {observation.product_key}")
        return super().record(observation)

    def exclude(self, observation: PriceObservation) -> bool:
        if "exclude" in self.broken:
            raise sqlite3.OperationalError(f"disk I/O error at {observation.product_key}")
        return super().exclude(observation)

    def long_reads(self) -> list[int]:
        """The reads of a rule, in days; the deduplicator's own look back only a few hours."""
        return [read.days for read in self.reads if read > DAY]


BOUGHT = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))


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

    def flags(self, source: str = "example") -> list[int]:
        rows = self.connection.execute(
            "SELECT exclude_from_baseline FROM price_observations WHERE source = ?", (source,)
        )
        return [flag for (flag,) in rows]

    def buy(self) -> None:
        """Two readers say they bought it: the post becomes a Great Deal."""
        self.handle(NewComments("example", "1", T0, BOUGHT))

    def edit(self) -> int:
        return asyncio.run(self.engine().add_details("example", "1", ("Resumo.",)))

    def warned(self) -> list[bool]:
        """Whether each message says it, the published ones and then the edits."""
        messages = [message for _, message in self.recorder.published] + self.recorder.edited
        return [WARNING in message.warnings for message in messages]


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
            world.buy()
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


def break_long_reads(world: World, broken: bool) -> None:
    world.history.fails_after = DAY if broken else None


@pytest.mark.parametrize("first_read", [True, False], ids=["then-fails", "then-works"])
def test_what_the_first_message_said_stands(first_read: bool) -> None:
    """A read that starts or stops failing never splits a post: message, channels and baseline."""
    world = World(config(HISTORY, anomaly=None))
    world.seed(*STEADY)
    break_long_reads(world, not first_read)
    world.handle(post())
    break_long_reads(world, first_read)
    world.history.reads.clear()
    assert world.edit() == 1
    world.buy()
    assert world.edit() == 2
    assert [name for name, _ in world.recorder.published] == ["public-hardware", "public-general"]
    assert world.warned() == [first_read] * 5
    assert world.flags() == [int(first_read)]
    assert world.history.long_reads() == []  # nothing is compared again


def test_a_replay_that_finishes_a_post_says_what_its_first_message_said() -> None:
    world = World(config(HISTORY, great_deals=price_drop(50)))
    world.seed(*STEADY)
    publish = world.recorder.publish

    async def only_the_first(destination: Destination, message: AlertMessage) -> str:
        world.recorder.down = bool(world.recorder.published)
        return await publish(destination, message)

    world.recorder.publish = only_the_first  # type: ignore[method-assign]
    engine = world.engine(retry=RetryPolicy(delays=()))
    with pytest.raises(ConnectionError):
        asyncio.run(engine.handle(post()))
    world.recorder.publish = publish  # type: ignore[method-assign]
    world.recorder.down = False
    world.settings = config(HISTORY, great_deals=price_drop(50), anomaly=None)
    world.history.fails_after = 55 * DAY  # the price drop reads, the usual price does not
    world.handle(post())
    assert [name for name, _ in world.recorder.published] == ["public-hardware", "public-general"]
    assert world.warned() == [True, True]
    assert world.flags() == [1]


@pytest.mark.parametrize("first_read", [True, False], ids=["then-fails", "then-works"])
@pytest.mark.parametrize("later", ["replay", "comments"])
def test_while_nothing_was_published_the_mark_can_still_be_found(
    later: str, first_read: bool
) -> None:
    """The first message of the post decides, and the baseline follows it."""
    rules = tuple(r.model_copy(update={"great_deals_only": True}) for r in BASE.routing_rules)
    quiet = {"routing_rules": rules} if later == "comments" else {}
    world = World(config(HISTORY, anomaly=None, **quiet))
    world.seed(*STEADY)
    world.recorder.down = later == "replay"
    break_long_reads(world, not first_read)
    engine = world.engine(retry=RetryPolicy(delays=()))
    if later == "replay":
        with pytest.raises(ConnectionError):
            asyncio.run(engine.handle(post()))
    else:
        asyncio.run(engine.handle(post()))
    assert (world.recorder.published, world.flags()) == ([], [int(first_read)])
    world.recorder.down = False
    break_long_reads(world, first_read)
    if later == "replay":
        world.handle(post())
    else:
        world.buy()
    assert world.recorder.published
    assert set(world.warned()) == {True}
    assert world.flags() == [1]


def test_an_edit_that_cannot_tell_leaves_the_message_as_it_is() -> None:
    world = World(config(HISTORY, **OFF))
    world.seed(*STEADY)
    world.handle(post())
    world.history.broken = {"is_excluded"}
    with pytest.raises(sqlite3.OperationalError):
        world.edit()
    assert world.recorder.edited == []


@pytest.mark.parametrize("read_too", [True, False], ids=["compared-again", "nothing-works"])
@pytest.mark.parametrize("later", ["comments", "replay"])
def test_a_next_channel_never_waits_for_the_mark(later: str, read_too: bool) -> None:
    """The runner stops at such an error, and the warning never holds a post (ADR 0117)."""
    world = World(config(HISTORY, anomaly=None))
    world.seed(*STEADY)
    world.handle(post())
    if later == "replay":  # the general channel is new for this post
        world.settings = config(HISTORY, anomaly=None, great_deals=price_drop(50))
        world.history.fails_after = None if read_too else 55 * DAY
    else:
        break_long_reads(world, not read_too)
    world.history.broken = {"is_excluded"}
    if later == "comments":
        world.buy()
    else:
        world.handle(post())
    assert [name for name, _ in world.recorder.published] == ["public-hardware", "public-general"]
    assert world.warned() == [True, read_too]


def test_a_warning_found_after_the_first_message_is_stored_too() -> None:
    """Two failures: the first read, then the mark. The next edit must not take the warning away."""
    world = World(config(HISTORY, anomaly=None))
    world.seed(*STEADY)
    break_long_reads(world, True)
    world.handle(post())
    break_long_reads(world, False)
    world.history.broken = {"is_excluded"}
    world.buy()
    assert world.warned() == [False, True]
    world.history.broken = set()
    world.edit()
    assert world.warned()[2:] == [True, True]
    assert world.flags() == [1]


def test_a_post_with_no_message_yet_never_waits_for_its_mark(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World(config(HISTORY, **OFF))
    world.seed(*STEADY)
    world.recorder.down = True
    with pytest.raises(ConnectionError):
        asyncio.run(world.engine(retry=RetryPolicy(delays=())).handle(post()))
    world.recorder.down = False
    world.history.broken = {"is_excluded"}
    with caplog.at_level(logging.WARNING, logger="uirasu.engine"):
        world.handle(post())
    assert world.warned() == [True]  # the comparison still found it
    (line,) = [r for r in caplog.records if r.name == "uirasu.engine"]
    assert "B0EXAMPLE9" not in JsonFormatter().format(line)


def doubtful(title: str = VIDEO_CARD) -> SourcePost:
    """The same deal, seen before with a doubtful title: it reaches only the owner (ADR 0111)."""
    at = T0 - timedelta(minutes=5)
    first = replace(
        raw(title, comparable=False), source="doubt", observed_at=at, personal_only=True
    )
    return SourcePost("doubt", "0", at, first)


@pytest.mark.parametrize("rules", [(HISTORY,), (CEILING, HISTORY)], ids=["usual", "both"])
def test_the_marked_price_of_a_twin_is_not_a_clean_sample(
    rules: tuple[dict[str, Any], ...],
) -> None:
    world = World(config(*rules, **OFF))
    world.seed(*STEADY)
    world.handle(doubtful("Example 8GB"))  # it does not say what it is: the ceiling lets it go
    assert world.flags("doubt") == [0]
    world.handle(post())
    assert world.warned()[-1] is True
    assert (world.flags("doubt"), world.flags()) == ([1], [1])
    key = OfferNormalizer(MARKET_BR).normalize(raw()).product_key
    clean = world.history.clean_observations(key, "BRL", since=T0 - 90 * DAY)
    assert [str(o.price.amount) for o in clean] == list(STEADY)
    world.connection.execute("DELETE FROM dedup_admissions")  # hours later: the twin is forgotten
    break_long_reads(world, True)
    assert world.edit() >= 1
    assert all(WARNING in message.warnings for message in world.recorder.edited)


@pytest.mark.parametrize(
    ("rules", "title"),
    [((HISTORY,), VIDEO_CARD), ((), VIDEO_CARD), ((), BUG_CARD), ((HISTORY,), BUG_CARD)],
    ids=["not-steep", "off", "off-bug", "bug"],
)
def test_without_a_price_mark_a_twin_counts_as_before(
    rules: tuple[dict[str, Any], ...], title: str
) -> None:
    """One price for the deal, recorded by the first post and left as it was (ADR 0111)."""
    world = World(config(*rules, **OFF))
    world.seed("10.00", "10.00", "10.00")
    world.handle(doubtful())
    world.handle(post(title))
    assert (world.flags("doubt"), world.flags()) == ([0], [])


@pytest.mark.parametrize(
    ("broken", "later"),
    [
        ("record", "twin"),
        ("record", "replay"),
        ("record", "comments"),
        ("exclude", "replay"),
        ("exclude", "comments"),
    ],
)
def test_a_mark_that_cannot_be_stored_is_not_given(
    broken: str, later: str, caplog: pytest.LogCaptureFixture
) -> None:
    """An edit could not find it again and would take the warning away. The post goes out."""
    rules = tuple(r.model_copy(update={"great_deals_only": True}) for r in BASE.routing_rules)
    more = {"routing_rules": rules, "anomaly": None} if later == "comments" else OFF
    world = World(config(HISTORY, **more))
    world.seed(*STEADY)
    if later == "twin":
        world.handle(doubtful())
    else:
        world.recorder.down = True
        break_long_reads(world, True)
        engine = world.engine(retry=RetryPolicy(delays=()))
        with contextlib.suppress(ConnectionError):
            asyncio.run(engine.handle(post()))
        world.recorder.down = False
        break_long_reads(world, False)
    before = len(world.recorder.published)
    caplog.clear()
    world.history.broken = {broken}
    with caplog.at_level(logging.WARNING, logger="uirasu.engine"):
        if later == "comments":
            world.buy()
        elif broken == "record" and later == "replay":
            with pytest.raises(sqlite3.OperationalError):  # as for any price that is not recorded
                world.handle(post())
            return
        else:
            world.handle(post())
    world.history.broken = set()
    world.edit()
    assert len(world.recorder.published) > before
    assert set(world.warned()) == {False}
    lines = [r for r in caplog.records if r.name == "uirasu.engine"]
    assert [r.message for r in lines] == ["price mark not stored, usual price ignored"]
    assert "B0EXAMPLE9" not in JsonFormatter().format(lines[0])


class Replayed:
    """A Source that sends the post, sends it again, and then the comments of two buyers."""

    id = "example"

    async def events(self) -> AsyncIterator[SourceEvent]:
        yield post()
        yield post()
        yield NewComments("example", "1", T0, BOUGHT)


def refuse(world: World, write: str) -> None:
    world.connection.execute(
        f"CREATE TRIGGER refuse BEFORE {write} ON price_observations "
        "WHEN NEW.source IN ('example', 'doubt') BEGIN SELECT RAISE(ABORT, 'refused'); END"
    )


CHANNELS = [("public-hardware", AlertKind.PROMOTION), ("public-general", AlertKind.PROMOTION)]


@pytest.mark.parametrize("rules", [(HISTORY,), (CEILING,), (CEILING, HISTORY)])
@pytest.mark.parametrize("write", ["INSERT", "UPDATE"])
def test_a_mark_that_the_database_refuses_never_stops_the_source(
    write: str, rules: tuple[dict[str, Any], ...]
) -> None:
    """The twin recorded the price, so without the mark the post needs no write at all."""
    plain, marked = World(config(anomaly=None)), World(config(*rules, anomaly=None))
    for world in (plain, marked):
        world.seed(*STEADY)
        world.handle(doubtful("Example 8GB"))
        refuse(world, write)
        for _ in range(2):
            report = asyncio.run(run_once(Replayed(), world.engine()))
            assert (report.handled, report.failed) == (3, 0)
    assert plain.recorder.reached() == marked.recorder.reached() == CHANNELS
    stored = write == "UPDATE"  # the price of the post is a new row, the one of the twin is not
    assert marked.warned() == [stored or CEILING in rules] * 2  # the channels agree
    assert marked.flags() == ([1] if stored else [])  # an edit finds what the messages said
    assert marked.flags("doubt") == [0]  # never before the one of the post


def test_a_price_refused_after_the_whole_mark_is_tried_again() -> None:
    """A limit in ADR 0118: the twin left the baseline, so a new try of the post writes a price."""
    world = World(config(HISTORY, anomaly=None))
    world.seed(*STEADY)
    world.handle(doubtful())
    world.handle(post())
    assert (world.flags("doubt"), world.flags()) == ([1], [1])
    refuse(world, "INSERT")
    with pytest.raises(sqlite3.IntegrityError):
        asyncio.run(run_once(Replayed(), world.engine()))
    world.connection.execute("DROP TRIGGER refuse")
    assert asyncio.run(run_once(Replayed(), world.engine())).handled == 3
    assert world.recorder.reached() == CHANNELS
    assert world.warned() == [True, True]


def test_a_twin_that_could_not_leave_the_baseline_leaves_it_later() -> None:
    world = World(config(HISTORY, anomaly=None))
    world.seed(*STEADY)
    world.handle(doubtful())
    world.history.broken = {"exclude"}
    world.handle(post())
    assert (world.warned(), world.flags("doubt"), world.flags()) == ([True], [0], [1])
    world.history.broken = set()
    world.buy()
    assert (world.warned(), world.flags("doubt")) == ([True, True], [1])


@pytest.mark.parametrize("rules", [(HISTORY,), (CEILING, HISTORY)], ids=["usual", "both"])
def test_only_the_price_of_the_twin_leaves_the_baseline(rules: tuple[dict[str, Any], ...]) -> None:
    """The same Source may send two prices of one product in the same second."""
    world = World(config(*rules, **OFF))
    world.seed(*STEADY)
    twin = doubtful("Example 8GB")
    world.handle(twin)
    world.handle(replace(twin, post_id="9", offer=replace(twin.offer, price="1.999,00")))
    world.handle(post())
    assert world.warned() == [True]
    rows = world.connection.execute(
        "SELECT amount, exclude_from_baseline FROM price_observations WHERE source = 'doubt'"
    )
    assert dict(rows.fetchall()) == {"4.90": 1, "1999.00": 0}


@pytest.mark.parametrize("rules", [(), (CEILING, HISTORY)], ids=["off", "on"])
@pytest.mark.parametrize("personal", [False, True], ids=["public", "personal-only"])
def test_a_price_that_the_post_itself_must_record_still_stops_it(
    personal: bool, rules: tuple[dict[str, Any], ...]
) -> None:
    """With no twin the price would be lost: the post is sent again, as for any other Offer."""
    world = World(config(*rules, **OFF))
    world.seed(*STEADY)
    world.history.broken = {"record"}
    with pytest.raises(sqlite3.OperationalError):
        world.handle(doubtful() if personal else post())
    assert world.recorder.published == []


@pytest.mark.parametrize(
    ("rules", "offered"),
    [((), {}), ((HISTORY,), {"comparable": False}), ((CEILING,), {"title": "Example 8GB"})],
    ids=["off", "not-comparable", "not-an-expensive-type"],
)
def test_a_twin_with_the_word_bug_does_not_record_the_price_of_the_post(
    rules: tuple[dict[str, Any], ...], offered: dict[str, Any]
) -> None:
    """Its price never was a clean sample, so the public post records its own, or stops."""
    world = World(config(*rules, **OFF))
    world.handle(doubtful(BUG_CARD))
    assert world.flags("doubt") == [1]
    world.history.broken = {"record"}
    with pytest.raises(sqlite3.OperationalError):
        world.handle(post(**offered))
    assert [name for name, _ in world.recorder.published] == ["personal-resale"]  # the twin's


def test_the_store_ceiling_needs_no_stored_mark() -> None:
    world = World(config(CEILING, HISTORY, **OFF))
    world.seed(*STEADY)
    world.handle(doubtful("Example 8GB"))
    world.history.broken = {"exclude"}
    world.handle(post())
    world.edit()
    assert world.recorder.published[-1][0] == "public-hardware"
    assert world.warned() == [True, True]


def test_an_edit_after_a_restart_keeps_the_warning() -> None:
    world = World(config(HISTORY))
    world.seed(*STEADY)
    world.handle(post())
    assert world.edit() == 1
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
