"""Contract tests for the PriceHistoryRepository port (issue #30).

They run against the in-memory reference implementation; the SQLite adapter (#31) must pass
``check_price_history_contract`` too.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from uirasu.adapters.memory_price_history import (
    InMemoryPriceHistoryRepository,
    UnknownProductError,
)
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.ports.price_history import DiscoveredProduct, PriceHistoryRepository, PriceObservation

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
KEY = ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")
OTHER = ProductKey(ProductKeyKind.NATIVE, "kabum:123456")


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def obs(price: Money, day: int, *, bug: bool = False, key: ProductKey = KEY) -> PriceObservation:
    return PriceObservation(
        product_key=key,
        price=price,
        observed_at=T0 + timedelta(days=day),
        source="example",
        exclude_from_baseline=bug,
    )


def check_price_history_contract(make: Callable[[], PriceHistoryRepository]) -> None:
    """What every PriceHistoryRepository adapter must do."""
    repo = make()
    assert isinstance(repo, PriceHistoryRepository)
    assert repo.get_product(KEY) is None
    assert repo.clean_prices(KEY, "BRL") == ()

    # Upsert: the seen window widens, the newest title wins, times are stored in UTC.
    first = repo.upsert_product(KEY, "SSD Kingston NV2 1TB", MARKET_BR, T0 + timedelta(days=2))
    assert isinstance(first, DiscoveredProduct)
    later = repo.upsert_product(KEY, "SSD NV2 1TB Kingston", MARKET_BR, T0 + timedelta(days=5))
    earlier = repo.upsert_product(KEY, "old title", MARKET_BR, T0)
    assert earlier.first_seen == T0
    assert earlier.last_seen == T0 + timedelta(days=5)
    assert earlier.title == later.title == "SSD NV2 1TB Kingston"
    assert repo.get_product(KEY) == earlier
    brasilia = timezone(timedelta(hours=-3))
    shifted = repo.upsert_product(
        KEY, "SSD NV2 1TB Kingston", MARKET_BR, datetime(2026, 12, 6, 9, 0, tzinfo=brasilia)
    )
    assert shifted.last_seen == datetime(2026, 12, 6, 12, 0, tzinfo=UTC)

    # Possible Price Bugs and other currencies never enter the clean series; oldest first.
    for observation in (
        obs(brl("349.90"), 3),
        obs(brl("99.90"), 4, bug=True),
        obs(brl("339.90"), 1),
        obs(usd("59.99"), 2),
        obs(brl("359.90"), 6),
    ):
        repo.record(observation)
    assert repo.clean_prices(KEY, "BRL") == (brl("339.90"), brl("349.90"), brl("359.90"))
    assert repo.clean_prices(KEY, "USD") == (usd("59.99"),)
    since = T0 + timedelta(days=3)
    assert repo.clean_prices(KEY, "BRL", since=since) == (brl("349.90"), brl("359.90"))
    assert repo.clean_prices(OTHER, "BRL") == ()

    # Products are independent.
    repo.upsert_product(OTHER, "SSD", MARKET_US, T0)
    repo.record(obs(usd("10"), 1, key=OTHER))
    assert repo.clean_prices(KEY, "USD") == (usd("59.99"),)
    assert repo.clean_prices(OTHER, "USD") == (usd("10"),)

    # Recording for a product that was never upserted is refused, and so is a naive `since`.
    with pytest.raises(LookupError):
        repo.record(obs(brl("1.00"), 1, key=ProductKey(ProductKeyKind.NATIVE, "terabyte:1")))
    with pytest.raises(ValueError, match="since"):
        repo.clean_prices(KEY, "BRL", since=datetime(2026, 12, 1))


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
