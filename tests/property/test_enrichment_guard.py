"""Only numbers grounded in the Offer may reach public copy (ADR 0020)."""

import re
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import (
    DEFAULT_MARKETS,
    MARKET_BR,
    MARKET_US,
    Market,
    Money,
    format_price,
)
from uirasu.enrichment.guard import safe_summary

pytestmark = pytest.mark.property
TOKEN = re.compile(r"\d+(?:[.,]\d+)*")
cents = st.integers(min_value=1, max_value=99_999_999).map(lambda n: Decimal(n) / 100)
tokens = st.from_regex(r"[0-9]{1,4}([.,][0-9]{1,3}){0,2}", fullmatch=True)


def _value(token: str, market: Market) -> Decimal | None:
    """An independent reading: grouped thousands, then an optional decimal part."""
    group, point = (".", ",") if market is MARKET_BR else (",", ".")
    grouped = rf"(?:\d+|\d{{1,3}}(?:{re.escape(group)}\d{{3}})+)(?:{re.escape(point)}\d+)?"
    if not re.fullmatch(grouped, token):
        return None
    return Decimal(token.replace(group, "").replace(point, "."))


@given(
    text=tokens,
    titled=tokens,
    sign=st.sampled_from(["", " ", "-", "+"]),
    amount=cents,
    market=st.sampled_from([MARKET_BR, MARKET_US]),
    same=st.sampled_from(["neither", "title", "price"]),
)
def test_only_title_text_or_exact_price(
    text: str, titled: str, sign: str, amount: Decimal, market: Market, same: str
) -> None:
    if same == "title":
        titled = text
    if same == "price":
        amount = _value(text, market) or amount
    summary = f"Nebula{sign}{text}"
    allowed = text in TOKEN.findall(titled) or _value(text, market) == amount
    result = safe_summary(summary, f"Box-{titled}GB", Money(amount, market.currency), market)
    assert result == (summary if allowed else None)


@given(amount=cents, market=st.sampled_from(list(DEFAULT_MARKETS.values())))
def test_formatted_price_always_passes(amount: Decimal, market: Market) -> None:
    price = Money(amount, market.currency)
    summary = f"Nebula: {format_price(price, market)}."
    assert safe_summary(summary, "Nebula", price, market) == summary


@given(st.characters(categories=("Cc", "Cf", "Zl", "Zp")))
def test_control_characters(c: str) -> None:
    assert safe_summary(f"a{c}b", "a", Money(Decimal(1), "BRL"), MARKET_BR) is None
