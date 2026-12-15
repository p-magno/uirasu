"""Property-based tests for the Coupon parser invariants (ADR 0070, ADR 0071, issue #192)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.coupon import parse_coupons
from uirasu.domain.money import Money

pytestmark = pytest.mark.property

T0 = datetime(2026, 12, 15, 3, 0, tzinfo=UTC)


def _discount_is_positive(discount: Money | Decimal) -> bool:
    if isinstance(discount, Money):
        return discount.amount > 0
    return discount > 0


@given(text=st.text())
def test_parsing_any_text_never_raises(text: str) -> None:
    parse_coupons(text, posted_at=T0)


@given(text=st.text())
def test_every_coupon_has_store_code_and_positive_discount(text: str) -> None:
    for coupon in parse_coupons(text, posted_at=T0):
        assert coupon.store
        assert coupon.code
        assert _discount_is_positive(coupon.discount)


@given(text=st.text())
def test_codes_never_contain_a_url_or_a_path(text: str) -> None:
    for coupon in parse_coupons(text, posted_at=T0):
        assert "http" not in coupon.code.lower()
        assert "/" not in coupon.code
        assert "." not in coupon.code


@given(
    text=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ \n$%.,:-/#",
    )
)
def test_text_without_any_digit_announces_no_coupon(text: str) -> None:
    assert parse_coupons(text, posted_at=T0) == ()
