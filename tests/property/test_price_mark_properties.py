"""No routing configuration loses a Destination because of the price mark (ADR 0117, ADR 0118)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
from uirasu.app.engine import Engine
from uirasu.config.loader import PriceBugConfig, RoutingRuleConfig, UirasuConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind, Destination
from uirasu.ports.price_history import PriceObservation
from uirasu.ports.publisher import AlertMessage
from uirasu.ports.source import NewComments, SourcePost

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
