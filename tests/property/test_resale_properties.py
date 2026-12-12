"""Property-based tests for exact Net Margin accounting and monotonicity (issue #23)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.resale import CuratedItem, net_margin

_CENTS = st.integers(min_value=1, max_value=10_000_000).map(lambda c: Decimal(c) / 100)
_FEE = st.integers(min_value=0, max_value=10_000).map(lambda b: Decimal(b) / 100)


def _brl(amount: Decimal) -> Money:
    return Money(amount, "BRL")


def _item(
    resale: Decimal, shipping: Decimal, fee_percent: Decimal, fee_fixed: Decimal
) -> CuratedItem:
    return CuratedItem(
        id="x",
        name="X",
        market=MARKET_BR,
        product_keys=frozenset({ProductKey(ProductKeyKind.NATIVE, "kabum:1")}),
        expected_resale_price=_brl(resale),
        shipping_cost=_brl(shipping),
        marketplace_fee_percent=fee_percent,
        marketplace_fee_fixed=_brl(fee_fixed),
        min_net_margin_percent=Decimal(10),
    )


@pytest.mark.property
@given(_CENTS, _CENTS, _CENTS, _FEE, _CENTS)
def test_accounting_identity_holds_exactly(
    resale: Decimal, shipping: Decimal, fixed: Decimal, fee_percent: Decimal, price: Decimal
) -> None:
    item = _item(resale, shipping, fee_percent, fixed)
    margin = net_margin(item, _brl(price))
    total = margin.amount + margin.purchase_price + item.shipping_cost + margin.fees
    assert total == item.expected_resale_price
    assert (margin.amount.amount > 0) == (margin.percent > 0)


@pytest.mark.property
@given(_CENTS, _CENTS, _FEE, _CENTS, _CENTS)
def test_paying_more_never_increases_the_margin(
    resale: Decimal, shipping: Decimal, fee_percent: Decimal, price: Decimal, extra: Decimal
) -> None:
    item = _item(resale, shipping, fee_percent, Decimal(0))
    cheaper = net_margin(item, _brl(price))
    dearer = net_margin(item, _brl(price + extra))
    assert dearer.amount < cheaper.amount
    assert dearer.percent < cheaper.percent or cheaper.percent <= 0


@pytest.mark.property
@given(_CENTS, _CENTS, _FEE, _CENTS, _CENTS)
def test_a_higher_resale_price_never_lowers_the_margin(
    resale: Decimal, shipping: Decimal, fee_percent: Decimal, price: Decimal, extra: Decimal
) -> None:
    low = net_margin(_item(resale, shipping, fee_percent, Decimal(0)), _brl(price))
    high = net_margin(_item(resale + extra, shipping, fee_percent, Decimal(0)), _brl(price))
    assert high.amount >= low.amount
