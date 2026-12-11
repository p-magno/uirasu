"""Hypothesis property-based tests for Money, Market, and locale price parsing."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import (
    MARKET_BR,
    MARKET_DE,
    MARKET_ES,
    MARKET_GB,
    MARKET_PT,
    MARKET_US,
    CurrencyMismatchError,
    Market,
    Money,
    format_price,
    parse_price,
)

ALL_MARKETS = (MARKET_BR, MARKET_US, MARKET_PT, MARKET_ES, MARKET_DE, MARKET_GB)
CURRENCIES = ("BRL", "USD", "EUR", "GBP", "CAD", "JPY", "KWD")

finite_amounts = st.decimals(
    min_value=Decimal("-999999999.99"),
    max_value=Decimal("999999999.99"),
    allow_nan=False,
    allow_infinity=False,
    places=2,
)

non_negative_cents = st.integers(min_value=0, max_value=99_999_999_999).map(
    lambda cents: Decimal(cents) / Decimal(100),
)

markets_strategy = st.sampled_from(ALL_MARKETS)
currencies_strategy = st.sampled_from(CURRENCIES)


@pytest.mark.property
@given(market=markets_strategy, amount=non_negative_cents)
def test_format_then_parse_round_trip_exact(market: Market, amount: Decimal) -> None:
    """Formatting any non-negative minor-unit Money and parsing it back is exact."""
    original = Money(amount, market.currency)
    rendered = format_price(original, market)
    parsed = parse_price(rendered, market)
    assert parsed == original
    assert parsed.currency == original.currency
    assert isinstance(parsed.amount, Decimal)


@pytest.mark.property
@given(
    locale=st.sampled_from([m.locale for m in ALL_MARKETS]),
    currency=currencies_strategy,
    raw_units=st.integers(min_value=0, max_value=9_999_999_999),
)
def test_cross_locale_format_parse_round_trip(
    locale: str,
    currency: str,
    raw_units: int,
) -> None:
    """Any currency formatted in any supported locale round-trips through parse_price."""
    zero = Money.zero(currency)
    scale = Decimal(10) ** (-zero.minor_units)
    original = Money(Decimal(raw_units) * scale, currency)
    rendered = format_price(original, locale=locale)
    parsed = parse_price(rendered, locale=locale)
    assert parsed == original


@pytest.mark.property
@given(
    currency=currencies_strategy,
    a=finite_amounts,
    b=finite_amounts,
)
def test_addition_and_subtraction_invariants(currency: str, a: Decimal, b: Decimal) -> None:
    """Same-currency addition is commutative and subtraction is its exact inverse."""
    ma = Money(a, currency)
    mb = Money(b, currency)
    zero = Money.zero(currency)

    assert ma + mb == mb + ma
    assert (ma + mb) - mb == ma
    assert (ma - mb) + mb == ma
    assert ma + zero == ma
    assert ma - ma == zero


@pytest.mark.property
@given(
    currency=currencies_strategy,
    a=finite_amounts,
    factor=st.integers(min_value=-1000, max_value=1000),
)
def test_scalar_multiplication_is_commutative_and_exact(
    currency: str,
    a: Decimal,
    factor: int,
) -> None:
    """Multiplying Money by an integer is commutative and preserves currency."""
    money = Money(a, currency)
    assert money * factor == factor * money
    assert (money * factor).currency == currency
    assert (money * factor).amount == a * factor


@pytest.mark.property
@given(
    c1=currencies_strategy,
    c2=currencies_strategy,
    a=finite_amounts,
    b=finite_amounts,
)
def test_mismatched_currencies_always_raise(
    c1: str,
    c2: str,
    a: Decimal,
    b: Decimal,
) -> None:
    """Arithmetic and ordering across distinct currencies always fail with CurrencyMismatchError."""
    if c1 == c2:
        return
    m1 = Money(a, c1)
    m2 = Money(b, c2)

    assert m1 != m2
    with pytest.raises(CurrencyMismatchError):
        _ = m1 + m2
    with pytest.raises(CurrencyMismatchError):
        _ = m1 - m2
    with pytest.raises(CurrencyMismatchError):
        _ = m1 < m2
    with pytest.raises(CurrencyMismatchError):
        _ = m1 <= m2
    with pytest.raises(CurrencyMismatchError):
        _ = m1 > m2
    with pytest.raises(CurrencyMismatchError):
        _ = m1 >= m2
    with pytest.raises(CurrencyMismatchError):
        _ = m1 / m2


@pytest.mark.property
@given(
    currency=currencies_strategy,
    value=st.floats(allow_nan=True, allow_infinity=True),
)
def test_money_always_rejects_floats(currency: str, value: float) -> None:
    """No float value is ever accepted as Money.amount."""
    with pytest.raises(TypeError):
        Money(value, currency)  # type: ignore[arg-type]
