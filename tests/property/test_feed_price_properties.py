"""Properties of the one-price rule for feed titles (issue #49, ADR 0041)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import MARKET_BR, Money, format_price, parse_price
from uirasu.sources.rss_feed import TitlePrice, title_price

pytestmark = pytest.mark.property

amounts = st.decimals(min_value=Decimal("0.01"), max_value=Decimal("999999.99"), places=2)
# Words that can never spell a price context: no digits or "$", and none of the letters that
# installment, discount, and unit words need ("juros", "parcela", "vezes", "off", "desconto",
# "ao mês", "por kg").
words = st.text(alphabet="bcghiklnqrstuwy ", max_size=30)


def shown(amount: Decimal) -> str:
    return format_price(Money(amount, "BRL"), MARKET_BR)


@given(amount=amounts, before=words, after=words)
def test_one_price_in_any_title_is_found_exactly(amount: Decimal, before: str, after: str) -> None:
    found = title_price(f"{before} {shown(amount)} {after}", MARKET_BR)
    assert found.reason is None
    assert found.text is not None
    assert parse_price(found.text, MARKET_BR).amount == amount


@given(first=amounts, second=amounts, middle=words)
def test_two_prices_are_never_guessed(first: Decimal, second: Decimal, middle: str) -> None:
    title = f"{shown(first)} {middle} {shown(second)}"
    assert title_price(title, MARKET_BR) == TitlePrice(None, "several prices")


@given(amount=amounts, installments=st.integers(min_value=2, max_value=24))
def test_an_installment_price_is_never_the_price(amount: Decimal, installments: int) -> None:
    title = f"Notebook {installments}x de {shown(amount)}"
    assert title_price(title, MARKET_BR) == TitlePrice(None, "installment price")
