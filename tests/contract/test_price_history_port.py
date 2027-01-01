"""Contract tests for the PriceHistoryRepository port (issue #30).

They run against the in-memory reference implementation; the SQLite adapter (#31) must pass
``check_price_history_contract`` too.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
from uirasu.adapters.sqlite_repository import SqliteOfferRepository, SqlitePriceHistoryRepository
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.url import CanonicalUrl
from uirasu.ports.price_history import (
    DiscoveredProduct,
    PriceHistoryRepository,
    PriceObservation,
    UnknownProductError,
)

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
BRASILIA = timezone(timedelta(hours=-3))
KEY = ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")
OTHER = ProductKey(ProductKeyKind.NATIVE, "kabum:123456")


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def obs(
    price: Money,
    day: float,
    *,
    bug: bool = False,
    key: ProductKey = KEY,
    source: str = "example",
    tz: timezone = UTC,
) -> PriceObservation:
    return PriceObservation(
        product_key=key,
        price=price,
        observed_at=(T0 + timedelta(days=day)).astimezone(tz),
        source=source,
        exclude_from_baseline=bug,
    )


def prices(observations: tuple[PriceObservation, ...]) -> tuple[Money, ...]:
    return tuple(o.price for o in observations)


def check_price_history_contract(make: Callable[[], PriceHistoryRepository]) -> None:
    """What every PriceHistoryRepository adapter must do."""
    repo = make()
    assert isinstance(repo, PriceHistoryRepository)
    assert repo.get_product(KEY) is None
    assert repo.clean_observations(KEY, "BRL") == ()

    assert repo.latest_urls((KEY,), MARKET_BR) == {}
    earlier = repo.upsert_product(KEY, "Lápis azul", MARKET_BR, T0)
    newer = repo.upsert_product(OTHER, "AZUL lápis %_'", MARKET_BR, T0 + timedelta(hours=1))
    assert repo.search_products("azul lapis", MARKET_BR, limit=2) == (newer, earlier)
    assert repo.search_products("lapis", MARKET_BR, limit=1) == (newer,)
    for literal in ("%", "_", "'"):
        assert repo.search_products(literal, MARKET_BR, limit=2) == (newer,)
    assert not repo.search_products("azul", MARKET_US, limit=1)
    assert not repo.search_products("azul verde", MARKET_BR, limit=1)
    repo = make()

    _check_store_links(repo)
    # Upsert: the seen window widens; the most recent sighting sets the title and the market.
    repo.upsert_product(KEY, "SSD Kingston NV2 1TB", MARKET_BR, T0 + timedelta(days=2))
    later = repo.upsert_product(KEY, "SSD NV2 1TB Kingston", MARKET_BR, T0 + timedelta(days=5))
    backfill = repo.upsert_product(KEY, "old title", MARKET_US, T0)
    assert backfill.first_seen == T0
    assert backfill.last_seen == T0 + timedelta(days=5)
    assert (backfill.title, backfill.market) == (later.title, MARKET_BR)
    assert repo.get_product(KEY) == backfill
    # Times come back in UTC (tzinfo included), whatever offset they were given with.
    shifted = repo.upsert_product(
        KEY, "SSD NV2 1TB Kingston", MARKET_BR, datetime(2026, 12, 6, 9, 0, tzinfo=BRASILIA)
    )
    assert shifted.last_seen == datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    assert shifted.last_seen.utcoffset() == timedelta(0)
    assert isinstance(shifted, DiscoveredProduct)

    # Possible Price Bugs and other currencies never enter the clean series; oldest first.
    for observation in (
        obs(brl("349.90"), 3),
        obs(brl("99.90"), 4, bug=True),
        obs(brl("339.90"), 1, tz=BRASILIA),
        obs(usd("59.99"), 2),
        obs(brl("359.90"), 6),
    ):
        assert repo.record(observation) is True
    clean = repo.clean_observations(KEY, "BRL")
    assert prices(clean) == (brl("339.90"), brl("349.90"), brl("359.90"))
    assert all(o.observed_at.utcoffset() == timedelta(0) for o in clean)
    assert prices(repo.clean_observations(KEY, "USD")) == (usd("59.99"),)

    # `since` is compared as an instant, whatever offset it has (02:00Z on day 3 here).
    since = (T0 + timedelta(days=2, hours=14)).astimezone(BRASILIA)
    assert prices(repo.clean_observations(KEY, "BRL", since=since)) == (
        brl("349.90"),
        brl("359.90"),
    )

    # Recording is idempotent: the same observation twice is stored once.
    assert repo.record(obs(brl("349.90"), 3)) is False
    assert prices(repo.clean_observations(KEY, "BRL")).count(brl("349.90")) == 1
    # Same price and time from another Source is another observation.
    assert repo.record(obs(brl("349.90"), 3, source="other")) is True

    # Observations at the same instant keep their recording order.
    repo.record(obs(brl("10.00"), 7))
    repo.record(obs(brl("20.00"), 7, source="second"))
    assert prices(repo.clean_observations(KEY, "BRL"))[-2:] == (brl("10.00"), brl("20.00"))

    # A product with only Possible Price Bugs has an empty clean series; products are independent.
    repo.upsert_product(OTHER, "SSD", MARKET_US, T0)
    repo.record(obs(usd("1.00"), 1, key=OTHER, bug=True))
    assert repo.clean_observations(OTHER, "USD") == ()
    assert prices(repo.clean_observations(KEY, "USD")) == (usd("59.99"),)

    # A stored price can leave the baseline later (ADR 0118): only that one, and it stays out.
    late = obs(brl("30.00"), 8)
    assert repo.exclude(late) is False  # nothing to leave out yet
    assert repo.is_excluded(late) is False
    assert repo.record(late) is True
    assert repo.record(obs(brl("30.00"), 8, source="other")) is True
    assert repo.record(obs(brl("31.00"), 8)) is True
    assert repo.record(obs(brl("30.00"), 5)) is True
    assert repo.is_excluded(late) is False
    same = obs(brl("30"), 8, tz=BRASILIA)  # the same instant and amount, written another way
    assert repo.exclude(same) is True
    assert repo.exclude(same) is False
    assert repo.is_excluded(same) is True
    assert repo.record(late) is False
    assert repo.is_excluded(late) is True
    kept = repo.clean_observations(KEY, "BRL", since=T0 + timedelta(days=8))
    assert [(o.price, o.source) for o in kept] == [
        (brl("30.00"), "other"),
        (brl("31.00"), "example"),
    ]
    for near in (
        obs(brl("30.00"), 8, source="other"),
        obs(brl("31.00"), 8),
        obs(usd("30.00"), 8),
        obs(brl("30.00"), 5),
        obs(brl("30.00"), 9),
        obs(brl("30.00"), 8, key=OTHER),
    ):
        assert repo.is_excluded(near) is False
    assert repo.is_excluded(obs(brl("99.90"), 4)) is True  # recorded as a Possible Price Bug

    # Refusals.
    with pytest.raises(UnknownProductError):
        repo.record(obs(brl("1.00"), 1, key=ProductKey(ProductKeyKind.NATIVE, "terabyte:1")))
    for currency in ("brl", "", "XYZ"):
        with pytest.raises(ValueError, match="currency"):
            repo.clean_observations(KEY, currency)
    with pytest.raises(ValueError, match="since"):
        repo.clean_observations(KEY, "BRL", since=datetime(2026, 12, 1))
    with pytest.raises(ValueError, match="seen"):
        repo.upsert_product(KEY, "SSD", MARKET_BR, datetime(2026, 12, 1))
    with pytest.raises(ValueError, match="title"):
        repo.upsert_product(KEY, " ", MARKET_BR, T0)


@pytest.mark.contract
def test_in_memory_reference_honours_the_contract() -> None:
    check_price_history_contract(InMemoryPriceHistoryRepository)


@pytest.mark.contract
def test_unknown_product_error_and_argument_types() -> None:
    assert issubclass(UnknownProductError, LookupError)
    with pytest.raises(TypeError):
        InMemoryPriceHistoryRepository().record("observation")  # type: ignore[arg-type]


@pytest.mark.unit
class TestModels:
    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"product_key": "amazon:B0BBWH1R8H"}, "product_key"),
            ({"price": brl("0")}, "price must be positive"),
            ({"price": Decimal("10")}, "price must be positive"),
            ({"observed_at": datetime(2026, 12, 1)}, "observed_at"),
            ({"source": " "}, "source"),
            ({"exclude_from_baseline": "yes"}, "exclude_from_baseline"),
        ],
    )
    def test_invalid_observation(self, changes: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "product_key": KEY,
            "price": brl("10"),
            "observed_at": T0,
            "source": "x",
        }
        base.update(changes)
        with pytest.raises(ValueError, match=message):
            PriceObservation(**base)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"product_key": "x"}, "product_key"),
            ({"title": ""}, "title"),
            ({"market": "BR"}, "market"),
            ({"first_seen": datetime(2026, 12, 1)}, "first_seen"),
            ({"last_seen": T0 - timedelta(days=1)}, "last_seen must not be before"),
        ],
    )
    def test_invalid_discovered_product(self, changes: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "product_key": KEY,
            "title": "SSD",
            "market": MARKET_BR,
            "first_seen": T0,
            "last_seen": T0,
        }
        base.update(changes)
        with pytest.raises(ValueError, match=message):
            DiscoveredProduct(**base)  # type: ignore[arg-type]


def _check_store_links(repo: PriceHistoryRepository) -> None:
    store = CanonicalUrl.parse("https://demo.example/latest")
    older = CanonicalUrl.parse("https://demo.example/older")
    short = CanonicalUrl.parse("https://amzn.to/example")
    foreign = CanonicalUrl.parse("https://demo.example/foreign")
    for day, key, market, url in (
        (2, KEY, MARKET_BR, store),
        (1, KEY, MARKET_BR, older),
        (3, KEY, MARKET_BR, short),
        (4, KEY, MARKET_US, foreign),
        (5, OTHER, MARKET_BR, short),
    ):
        seen = T0 + timedelta(days=day)
        if isinstance(repo, InMemoryPriceHistoryRepository):
            repo.urls.append((key, market, seen, url))
        else:
            assert isinstance(repo, SqlitePriceHistoryRepository)
            offer = Offer(
                "Cube", Money(Decimal("12"), market.currency), market, key, "demo", seen, url
            )
            SqliteOfferRepository(repo.connection).save("demo", str(day), seen, offer)
    assert repo.latest_urls((KEY, OTHER), MARKET_BR) == {KEY: store}
    assert repo.latest_urls((KEY,), MARKET_US) == {KEY: foreign}
    assert repo.latest_urls((), MARKET_BR) == {}
