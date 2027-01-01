"""The price mark never costs a Destination nor changes within a post (ADR 0117, ADR 0118)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import event, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
from uirasu.app.engine import Engine
from uirasu.config.loader import PriceBugConfig, RoutingRuleConfig, UirasuConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import Deduplicator, OfferNormalizer, ProductKey, RawOffer
from uirasu.domain.routing import AlertKind, Destination
from uirasu.ports.price_history import PriceObservation
from uirasu.ports.publisher import AlertMessage, MessageRejectedError
from uirasu.ports.source import NewComments, SourcePost

URL = "https://www.amazon.com.br/dp/B0EXAMPLE9"
T0 = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
BASE = load_config(DEFAULT_CONFIG)
WITHOUT = PriceBugConfig(extreme_discount_percent="90", signals=("bug",))
WITH = PriceBugConfig(
    extreme_discount_percent="90",
    signals=("bug",),
    store_max_price={"amazon": "5.00"},
    expensive_product_types=("placa de vídeo",),
    history={"min_samples": 3, "lookback_days": 60, "max_spread": "1.5"},
)
PERSONAL, PUBLIC = "personal-resale", ("public-general", "public-hardware")


@st.composite
def _rule(draw: st.DrawFn) -> RoutingRuleConfig:
    kind = draw(st.sampled_from(["promotion", "possible_price_bug", "resale_opportunity"]))
    names = [PERSONAL] if kind == "resale_opportunity" else [PERSONAL, *PUBLIC]
    return RoutingRuleConfig(
        market="BR",
        niche=draw(st.sampled_from(["*", "hardware", "games"])),
        classification=kind,
        destinations=tuple(draw(st.lists(st.sampled_from(names), min_size=1, unique=True))),
        great_deals_only=kind != "resale_opportunity" and draw(st.booleans()),
    )


class _Recorder:
    def __init__(self) -> None:
        self.published: list[tuple[str, AlertKind, bool]] = []

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        warned = any("bug de preço" in w for w in message.warnings)
        self.published.append((destination.id, message.kind, warned))
        return str(len(self.published))

    async def edit(self, publication_id: str, message: AlertMessage) -> None: ...


def _run(
    settings: UirasuConfig, raw: RawOffer, earlier: Sequence[Decimal], bought: bool
) -> list[tuple[str, AlertKind, bool]]:
    history, recorder = InMemoryPriceHistoryRepository(), _Recorder()
    key = OfferNormalizer(MARKET_BR).normalize(raw).product_key
    history.upsert_product(key, "seeded", MARKET_BR, T0 - timedelta(days=30))
    for days, amount in enumerate(earlier, start=1):
        at = T0 - timedelta(days=days)
        history.record(PriceObservation(key, Money(amount, "BRL"), at, "other"))
    engine = Engine(
        settings,
        {"terminal": recorder},
        InMemoryOfferRepository(),
        price_history=history,
        clock=lambda: T0,
    )

    async def events() -> None:
        await engine.handle(SourcePost("example", "1", T0, raw))
        if bought:
            words = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
            await engine.handle(NewComments("example", "1", T0, words))

    asyncio.run(events())
    return recorder.published


@pytest.mark.property
@hypothesis_settings(deadline=None)
@given(
    rules=st.lists(_rule(), min_size=1, max_size=6),
    single_channel=st.booleans(),
    title=st.sampled_from(
        ["Placa de Vídeo Example 8GB", "SSD Kingston NV2 1TB", "BUG Placa de Vídeo Example 8GB"]
    ),
    asin=st.sampled_from(["B0EXAMPLE9", "B0EXAMPLE1"]),  # the second one is a Curated Item
    price=st.sampled_from(["4,90", "30,00", "150,00", "1500,00"]),
    earlier=st.lists(st.sampled_from([Decimal("300.00"), Decimal("310.00")]), max_size=7),
    comparable=st.booleans(),
    bought=st.booleans(),
)
def test_the_rules_never_change_where_an_offer_goes(
    rules: list[RoutingRuleConfig],
    single_channel: bool,
    title: str,
    asin: str,
    price: str,
    earlier: list[Decimal],
    comparable: bool,
    bought: bool,
) -> None:
    settings = BASE.model_copy(
        update={
            "routing_rules": tuple(rules),
            "single_channel_stores": ("amazon",) if single_channel else (),
        }
    )
    url = f"https://www.amazon.com.br/dp/{asin}"
    raw = RawOffer(title, price, "example", T0, url=url, price_comparable=comparable)
    before, after = (
        _run(settings.model_copy(update={"price_bug": keys}), raw, earlier, bought)
        for keys in (WITHOUT, WITH)
    )
    assert [(name, kind) for name, kind, _ in after] == [(name, kind) for name, kind, _ in before]
    assert all(new or not old for (*_, old), (*_, new) in zip(before, after, strict=True))


class _Trouble(InMemoryPriceHistoryRepository):
    """A price history where the operations in ``broken`` fail."""

    def __init__(self) -> None:
        super().__init__()
        self.broken: frozenset[str] = frozenset()

    def _try(self, operation: str) -> None:
        if operation in self.broken:
            raise OSError(operation)

    def clean_observations(
        self, product_key: ProductKey, currency: str, *, since: datetime | None = None
    ) -> tuple[PriceObservation, ...]:
        assert since is not None
        self._try("long read" if T0 - since > timedelta(days=1) else "short read")
        return super().clean_observations(product_key, currency, since=since)

    def record(self, observation: PriceObservation) -> bool:
        self._try("record")
        return super().record(observation)

    def exclude(self, observation: PriceObservation) -> bool:
        self._try("exclude")
        return super().exclude(observation)

    def is_excluded(self, observation: PriceObservation) -> bool:
        self._try("is_excluded")
        return super().is_excluded(observation)


class _Channels:
    """The messages of the post in the channels; ``left`` is how many more it accepts."""

    def __init__(self) -> None:
        self.left = 0
        self.said: dict[str, list[bool]] = {}  # by message: as published, then each edit
        self.reached: list[str] = []

    @property
    def warned(self) -> list[bool]:
        return [warned for said in self.said.values() for warned in said]

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        if not self.left:
            raise MessageRejectedError(destination.id, "down")
        self.left -= 1
        self.reached.append(destination.id)
        publication_id = str(len(self.said))
        self.said[publication_id] = [any("bug de preço" in w for w in message.warnings)]
        return publication_id

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        self.said[publication_id].append(any("bug de preço" in w for w in message.warnings))


OPERATIONS = ("long read", "short read", "record", "exclude", "is_excluded")
_steps = st.lists(
    st.tuples(
        st.sampled_from(["post", "comments", "edit"]),
        st.frozensets(st.sampled_from(OPERATIONS)),
        st.integers(0, 2),
    ),
    max_size=6,
)


@pytest.mark.property
@hypothesis_settings(deadline=None)
@given(
    first=st.tuples(st.frozensets(st.sampled_from(OPERATIONS)), st.integers(0, 2)),
    steps=_steps,
    twin=st.booleans(),
    anything=st.booleans(),
    price=st.sampled_from(["200,00", "1.900,00"]),
)
def test_no_failure_makes_a_post_say_two_things(
    first: tuple[frozenset[str], int],
    steps: list[tuple[str, frozenset[str], int]],
    twin: bool,
    anything: bool,
    price: str,
) -> None:
    """What the first message said, every later one and every edit say, and so does the baseline.

    With ``anything``, the mark may also fail with a second failure, a limit in ADR 0118: messages
    may then differ, but none loses the warning it had.
    """
    history, channels, offers = _Trouble(), _Channels(), InMemoryOfferRepository()
    raw = RawOffer(
        "Placa de vídeo Example 8GB", price, "example", T0, url=URL, price_comparable=True
    )
    key = OfferNormalizer(MARKET_BR).normalize(raw).product_key
    history.upsert_product(key, "seeded", MARKET_BR, T0 - timedelta(days=30))
    for days in (1, 2, 3):
        at = T0 - timedelta(days=days)
        history.record(PriceObservation(key, Money(Decimal(2000 + days), "BRL"), at, "other"))
    settings = BASE.model_copy(update={"price_bug": WITH, "anomaly": None})
    dedup = Deduplicator(timedelta(hours=6))

    def engine() -> Engine:  # a restart
        return Engine(
            settings,
            {"terminal": channels},
            offers,
            price_history=history,
            dedup=dedup,
            clock=lambda: T0,
        )

    def do(step: str) -> None:
        if step == "edit":
            asyncio.run(engine().add_details("example", "1", ("Resumo.",)))
            return
        words = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
        post = SourcePost("example", "1", T0, raw)
        news = post if step == "post" else NewComments("example", "1", T0, words)
        asyncio.run(engine().handle(news))

    if twin:
        at = T0 - timedelta(minutes=5)
        seen = replace(
            raw, source="doubt", observed_at=at, personal_only=True, price_comparable=False
        )
        asyncio.run(engine().handle(SourcePost("doubt", "0", at, seen)))
        channels.said = {"owner": []}  # of the twin, which the post may take over
    others = hard_to_exclude = False
    for step, broken, left in (("post", *first), *steps):
        others = others or bool(broken - {"is_excluded"})
        if others and step != "edit" and not anything:
            broken -= {"is_excluded"}
        hard_to_exclude = hard_to_exclude or "exclude" in broken
        history.broken, channels.left = broken, left
        with contextlib.suppress(OSError, LookupError):  # a post that stops is sent again
            do(step)
    assert all(said == sorted(said) for said in channels.said.values())
    if anything:
        return
    assert len(set(channels.warned)) <= 1
    if channels.warned:
        history.broken = frozenset()
        own = PriceObservation(key, OfferNormalizer(MARKET_BR).normalize(raw).price, T0, "example")
        clean = history.clean_observations(key, "BRL", since=T0 - timedelta(hours=1))
        assert history.is_excluded(own) is channels.warned[0]
        if not (twin and hard_to_exclude):  # the price of the twin waits for the next try
            assert not (clean and channels.warned[0])
    event(f"messages and edits: {len(channels.warned)}, warned: {channels.warned[:1]}")


@pytest.mark.property
@hypothesis_settings(deadline=None)
@given(
    twin=st.sampled_from(["", "Example 8GB", "Placa de vídeo Example 8GB", "BUG Example 8GB"]),
    steps=st.lists(
        st.tuples(
            st.sampled_from(["post", "rival", "comments", "prune"]),
            st.frozensets(st.sampled_from(OPERATIONS)),
        ),
        max_size=6,
    ),
    persistent=st.frozensets(st.sampled_from(OPERATIONS), max_size=2),
    price=st.sampled_from(["4,90", "200,00", "1.900,00"]),
)
def test_the_price_mark_stops_a_source_only_in_the_known_limit(
    twin: str, steps: list[tuple[str, frozenset[str]]], persistent: frozenset[str], price: str
) -> None:
    """Whatever fails, a post or a comment stops with the triggers when it stops without them.

    The limit is in ADR 0118: the mark took the price of the twin out of the baseline, and later the
    database refuses the price that a new try of the deal writes.
    """
    raw = RawOffer(
        "Placa de vídeo Example 8GB", price, "example", T0, url=URL, price_comparable=True
    )
    rival = replace(raw, source="rival", observed_at=T0 + timedelta(minutes=1))
    key = OfferNormalizer(MARKET_BR).normalize(raw).product_key
    words = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
    news = {
        "post": SourcePost("example", "1", T0, raw),
        "rival": SourcePost("rival", "2", rival.observed_at, rival),
        "comments": NewComments("example", "1", T0, words),
    }

    def run(keys: PriceBugConfig) -> tuple[list[bool], list[bool], list[str]]:
        history, channels, offers = _Trouble(), _Channels(), InMemoryOfferRepository()
        channels.left = 100
        history.upsert_product(key, "seeded", MARKET_BR, T0 - timedelta(days=30))
        for days in (1, 2, 3):
            at = T0 - timedelta(days=days)
            history.record(PriceObservation(key, Money(Decimal(2000 + days), "BRL"), at, "other"))
        settings = BASE.model_copy(update={"price_bug": keys, "anomaly": None})
        dedup = Deduplicator(timedelta(hours=6))
        at = T0 - timedelta(minutes=5)
        seen = replace(raw, title=twin or "x", source="doubt", observed_at=at, personal_only=True)
        first = [("twin", SourcePost("doubt", "0", at, seen), frozenset[str]())] if twin else []
        stopped, hidden = [], []  # by step: whether the twin had already left the baseline
        own = OfferNormalizer(MARKET_BR).normalize(seen)
        for step, event_, broken in (*first, *((s, news.get(s), b) for s, b in steps)):
            if event_ is None:
                dedup = Deduplicator(timedelta(hours=6))
                continue
            history.broken = frozenset()
            hidden.append(
                history.is_excluded(PriceObservation(key, own.price, own.observed_at, own.source))
            )
            history.broken = broken | persistent if step != "twin" else broken
            engine = Engine(
                settings,
                {"terminal": channels},
                offers,
                price_history=history,
                dedup=dedup,
                clock=lambda: T0,
            )
            try:
                asyncio.run(engine.handle(event_))
            except OSError:
                stopped.append(True)
            else:
                stopped.append(False)
        return stopped, hidden, channels.reached

    (without, bug, before), (with_keys, hidden, after) = run(WITHOUT), run(WITH)
    refused = [("record" in b | persistent) for s, b in steps if s != "prune"]
    refused = [False] * (len(without) - len(refused)) + refused
    for old, new, by_word, left, record in zip(
        without, with_keys, bug, hidden, refused, strict=True
    ):
        if old != new:
            assert (new, record, left, by_word) == (True, True, True, False)
            event("the known limit")
            return
    assert after == before
    event(f"stopped in both: {sum(without)}")
