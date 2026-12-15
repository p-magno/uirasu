"""Property-based tests for WatchRule matching invariants (ADR 0068, issue #188)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.watch import WatchRule

pytestmark = pytest.mark.property

T0 = datetime(2026, 12, 15, 3, 0, tzinfo=UTC)
_NORMALIZER = OfferNormalizer(MARKET_BR)
_WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=2, max_size=10)


def _make_offer(title: str, amount: Decimal) -> object:
    return _NORMALIZER.normalize(
        RawOffer(
            title=title,
            price=amount,
            source="example",
            observed_at=T0,
            url="https://www.amazon.com.br/dp/B0EXAMPLE1",
        )
    )


@given(
    required=_WORD,
    extra=_WORD,
    price=st.decimals(min_value=Decimal("1.00"), max_value=Decimal("5000.00"), places=2),
    cap=st.decimals(min_value=Decimal("1.00"), max_value=Decimal("5000.00"), places=2),
)
def test_price_above_max_price_never_matches(
    required: str, extra: str, price: Decimal, cap: Decimal
) -> None:
    rule = WatchRule(
        id="prop-price",
        name="Property Watch",
        market=MARKET_BR,
        required_words=(required,),
        destinations=("dest",),
        max_price=Money(cap, "BRL"),
    )
    offer = _make_offer(f"{required} {extra}", price)
    assert rule.matches(offer) is (price <= cap)  # type: ignore[arg-type]


@given(required=_WORD, forbidden=_WORD)
def test_excluded_word_always_rejects_even_when_required_present(
    required: str, forbidden: str
) -> None:
    rule = WatchRule(
        id="prop-exclude",
        name="Exclude Watch",
        market=MARKET_BR,
        required_words=(required,),
        excluded_words=(forbidden,),
        destinations=("dest",),
    )
    offer = _make_offer(f"{required} {forbidden}", Decimal("100.00"))
    assert rule.matches(offer) is False  # type: ignore[arg-type]


@given(word=_WORD, prefix=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=4))
def test_glued_prefix_never_triggers_whole_word_match(word: str, prefix: str) -> None:
    rule = WatchRule(
        id="prop-whole",
        name="Whole Word Watch",
        market=MARKET_BR,
        required_words=(word,),
        destinations=("dest",),
    )
    offer = _make_offer(f"{prefix}{word}", Decimal("100.00"))
    assert rule.matches(offer) is False  # type: ignore[arg-type]
