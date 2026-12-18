"""Synthetic provenance evidence (ADR 0044)."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
from uirasu.adapters.sqlite_migrations import connect, migrate
from uirasu.adapters.sqlite_repository import SqlitePriceHistoryRepository
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.ports.price_history import PriceObservation
from uirasu.provenance import Repeat, SourceProvenance, source_provenance

POSTS = (
    ("one", "b", 5),
    ("one", "a", 0),
    ("one", "b", 8),
    ("two", "a", 1),
    ("two", "b", 3.5),
    ("three", "b", 2),
    ("three", "a", 9),
    ("four", "c", 1),
    ("four", "b", 2),
)
EXPECTED = (
    SourceProvenance("a", 3, 2, 2 / 3, (Repeat("b", 2.5), Repeat("b", 5)), "b"),
    SourceProvenance("b", 4, 1, 0.25, (Repeat("a", 7),), "a"),
    SourceProvenance("c", 1, 1, 1, (Repeat("b", 1),), None),
)


def populate(history, posts):
    for product, source, seconds in posts:
        key = ProductKey(ProductKeyKind.NATIVE, f"example:{product}")
        time = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)
        history.upsert_product(key, "Example", MARKET_BR, time)
        history.record(
            PriceObservation(
                key, Money(Decimal("10"), "BRL"), time, source, exclude_from_baseline=seconds == 0
            )
        )


@pytest.mark.property
@given(st.permutations(POSTS))
def test_order_and_replays_do_not_change_report(posts):
    history = InMemoryPriceHistoryRepository()
    populate(history, posts)
    populate(history, posts)
    assert source_provenance(history) == EXPECTED


@pytest.mark.integration
def test_sqlite_report():
    with closing(connect(":memory:")) as connection:
        migrate(connection)
        history = SqlitePriceHistoryRepository(connection)
        assert source_provenance(history) == ()
        populate(history, POSTS)
        assert source_provenance(history) == EXPECTED


@pytest.mark.unit
def test_shared_first_and_tied_votes_do_not_imply_an_origin():
    history = InMemoryPriceHistoryRepository()
    populate(
        history,
        (
            ("one", "a", 1),
            ("one", "b", 1),
            ("one", "c", 3),
            ("two", "a", 0),
            ("two", "c", 1),
            ("three", "b", 0),
            ("three", "c", 1),
        ),
    )
    repeats = (Repeat("c", 1), Repeat("c", 2))
    assert source_provenance(history) == (
        SourceProvenance("a", 2, 2, 1, repeats, None),
        SourceProvenance("b", 2, 2, 1, repeats, None),
        SourceProvenance("c", 3, 0, 0, (), None),
    )
