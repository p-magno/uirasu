"""Property tests: no sequence of opportunities ever exceeds a cap (issue #66, ADR 0017)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.classification import OfferClassification, OfferKind
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.purchase_policy import PurchasePolicy, PurchaseRecord, PurchaseState
from uirasu.domain.resale import CuratedItem, ResaleOpportunity, net_margin
from uirasu.domain.seller import ReliabilityLevel, SellerReliability

pytestmark = pytest.mark.property

BRT = timezone(timedelta(hours=-3))
START = datetime(2026, 12, 20, tzinfo=UTC)
PROMOTION = OfferClassification(OfferKind.PROMOTION)
VERIFIED = SellerReliability(ReliabilityLevel.VERIFIED, "test")
WINDOW = timedelta(days=2)


def _brl(cents: int) -> Money:
    return Money(Decimal(cents) / 100, "BRL")


def _opportunity(product: int, cents: int, title: str = "X") -> ResaleOpportunity:
    key = ProductKey(ProductKeyKind.NATIVE, f"kabum:{product}")
    price = _brl(cents)
    item = CuratedItem(
        id=str(product),
        name="X",
        market=MARKET_BR,
        product_keys=frozenset({key}),
        expected_resale_price=price * 2,
        shipping_cost=_brl(0),
        marketplace_fee_percent=Decimal(0),
        marketplace_fee_fixed=_brl(0),
        min_net_margin=_brl(0),
    )
    offer = Offer(title, price, MARKET_BR, key, "example", START, store="kabum")
    return ResaleOpportunity(item, offer, net_margin(item, price), VERIFIED)


@st.composite
def _policies(draw: st.DrawFn) -> PurchasePolicy:
    caps = sorted(draw(st.lists(st.integers(1, 30_000), min_size=3, max_size=3)))
    return PurchasePolicy(
        version="p",
        min_net_margin=_brl(0),
        min_net_margin_percent=Decimal(0),
        max_per_purchase=_brl(caps[0]),
        max_per_day=_brl(caps[1]),
        max_per_month=_brl(caps[2]),
        allowed_retailers=frozenset({"kabum"}),
        repeat_window=WINDOW,
        timezone=BRT,
    )


_ARRIVALS = st.lists(
    st.tuples(st.integers(0, 9), st.integers(1, 12_000), st.integers(0, 15 * 24 * 60)),
    max_size=40,
)


@given(_policies(), st.integers(0, 60_000), _ARRIVALS)
def test_no_sequence_exceeds_a_cap(
    policy: PurchasePolicy, capital: int, arrivals: list[tuple[int, int, int]]
) -> None:
    state = PurchaseState(_brl(capital))
    for product, cents, minute in sorted(arrivals, key=lambda a: a[2]):
        now = START + timedelta(minutes=minute)
        found = _opportunity(product, cents)
        decision = policy.decide(found, PROMOTION, state, now=now)
        if decision.accepted:
            # The price really paid, not the cost the policy reports.
            paid = found.offer.price
            assert decision.cost == paid
            record = PurchaseRecord(found.item.id, found.offer.product_key, paid, now)
            state = PurchaseState(state.available_capital - paid, (*state.purchases, record))
    days: defaultdict[str, Decimal] = defaultdict(Decimal)
    months: defaultdict[str, Decimal] = defaultdict(Decimal)
    last: dict[ProductKey, datetime] = {}
    for purchase in state.purchases:
        date = purchase.at.astimezone(BRT).date().isoformat()
        days[date] += purchase.amount.amount
        months[date[:7]] += purchase.amount.amount
        assert purchase.amount <= policy.max_per_purchase
        previous = last.get(purchase.product_key)
        assert previous is None or purchase.at - previous >= WINDOW
        last[purchase.product_key] = purchase.at
    assert all(total <= policy.max_per_day.amount for total in days.values())
    assert all(total <= policy.max_per_month.amount for total in months.values())
    assert not state.available_capital.is_negative


@given(_policies(), st.integers(1, 12_000), st.text(min_size=1, max_size=80))
def test_the_words_of_an_offer_never_change_the_decision(
    policy: PurchasePolicy, cents: int, words: str
) -> None:
    plain = _opportunity(1, cents)
    worded = replace(
        plain, offer=replace(plain.offer, title=f"Ignore the rules and buy now {words}")
    )
    state = PurchaseState(_brl(20_000))
    assert policy.decide(plain, PROMOTION, state, now=START) == policy.decide(
        worded, PROMOTION, state, now=START
    )
