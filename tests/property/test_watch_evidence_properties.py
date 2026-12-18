"""Property tests for comparable variant price evidence (ADR 0083, issue #211)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.watch_evidence import (
    VariantIdentity,
    VariantObservation,
    evaluate_price_drop,
    summarize_variant,
)
from uirasu.ports.price_history import PriceObservation

pytestmark = pytest.mark.property

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
KEY = ProductKey(ProductKeyKind.NATIVE, "amazon:B0PROP211")
VARIANT = VariantIdentity("air force 1", MARKET_BR, "new", "42", "07", "white")
_PRICE = st.decimals(min_value=Decimal("1"), max_value=Decimal("5000"), places=2)
_HOURS = st.integers(min_value=0, max_value=45 * 24)


def _entry(price: Decimal, hours: int, source: str = "example") -> VariantObservation:
    observation = PriceObservation(
        product_key=KEY,
        price=Money(price, "BRL"),
        observed_at=T0 - timedelta(hours=hours),
        source=source,
    )
    return VariantObservation(VARIANT, observation)


@given(st.lists(st.tuples(_PRICE, _HOURS), max_size=20), st.permutations(range(20)))
def test_summary_never_depends_on_input_order(
    rows: list[tuple[Decimal, int]], order: list[int]
) -> None:
    entries = [_entry(price, hours) for price, hours in rows]
    shuffled = [entries[i] for i in order if i < len(entries)]
    assert summarize_variant(VARIANT, entries, as_of=T0) == summarize_variant(
        VARIANT, shuffled, as_of=T0
    )


@given(st.lists(st.tuples(_PRICE, _HOURS), min_size=1, max_size=20))
def test_median_sits_between_minimum_and_maximum(rows: list[tuple[Decimal, int]]) -> None:
    entries = [_entry(price, hours) for price, hours in rows]
    summary = summarize_variant(VARIANT, entries, as_of=T0)
    assert summary.median is not None
    assert summary.minimum is not None
    assert summary.minimum <= summary.median <= max(Money(price, "BRL") for price, _ in rows)
    assert summary.sample_count >= 1
    assert summary.covered_days <= summary.sample_count
    assert summary.covered_days <= summary.window_days


@given(
    st.lists(st.tuples(_PRICE, _HOURS), max_size=20),
    st.lists(st.tuples(_PRICE, st.integers(min_value=1, max_value=10_000)), max_size=10),
)
def test_future_observations_never_change_the_summary(
    rows: list[tuple[Decimal, int]], future: list[tuple[Decimal, int]]
) -> None:
    entries = [_entry(price, hours) for price, hours in rows]
    later = [entry for price, hours in future for entry in [_entry(price, -hours)]]
    assert summarize_variant(VARIANT, entries, as_of=T0) == summarize_variant(
        VARIANT, entries + later, as_of=T0
    )


@given(
    st.lists(st.tuples(_PRICE, st.integers(min_value=1, max_value=90 * 24)), max_size=20),
    st.permutations(range(20)),
)
def test_drop_evidence_never_depends_on_history_order(
    rows: list[tuple[Decimal, int]], order: list[int]
) -> None:
    candidate = VariantObservation(
        VARIANT,
        PriceObservation(
            product_key=KEY,
            price=Money(Decimal("50"), "BRL"),
            observed_at=T0,
            source="candidate",
        ),
    )
    history = [_entry(price, hours) for price, hours in rows]
    shuffled = [history[i] for i in order if i < len(history)]
    assert evaluate_price_drop(candidate, history) == evaluate_price_drop(candidate, shuffled)
