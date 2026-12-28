"""Property tests for PurchasePolicy caps and shadow mode (#66, #67; ADR 0017, ADR 0115)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.classification import OfferClassification, OfferKind
from uirasu.domain.money import MARKET_BR, MARKET_US, Market, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.purchase_policy import (
    PurchasePolicy,
    PurchaseRecord,
    PurchaseRule,
    PurchaseState,
)
from uirasu.domain.resale import CuratedItem, ResaleOpportunity, net_margin
from uirasu.domain.seller import ReliabilityLevel, SellerReliability

pytestmark = pytest.mark.property

BRT = timezone(timedelta(hours=-3))
START = datetime(2026, 12, 20, tzinfo=UTC)
PROMOTION = OfferClassification(OfferKind.PROMOTION)
PRICE_BUG = OfferClassification(OfferKind.POSSIBLE_PRICE_BUG, ("price error",))
VERIFIED = SellerReliability(ReliabilityLevel.VERIFIED, "test")
WINDOW = timedelta(days=2)
_SOURCE_POOL = ("group-a", "group-b", "Group-A", "group-a2", "direct")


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


def _custom_opportunity(
    *,
    product: int,
    price_cents: int,
    resale_cents: int,
    store: str | None,
    level: ReliabilityLevel,
    source: str,
    market: Market,
) -> ResaleOpportunity:
    key = ProductKey(ProductKeyKind.NATIVE, f"kabum:{product}")
    price = Money(Decimal(price_cents) / 100, market.currency)
    resale = Money(Decimal(resale_cents) / 100, market.currency)
    zero = Money(Decimal(0), market.currency)
    item = CuratedItem(
        id=str(product),
        name="X",
        market=market,
        product_keys=frozenset({key}),
        expected_resale_price=resale,
        shipping_cost=zero,
        marketplace_fee_percent=Decimal(0),
        marketplace_fee_fixed=zero,
        min_net_margin=zero,
    )
    offer = Offer("X", price, market, key, source, START, store=store)
    return ResaleOpportunity(item, offer, net_margin(item, price), SellerReliability(level, "test"))


@st.composite
def _policies_with_margins(draw: st.DrawFn) -> PurchasePolicy:
    caps = sorted(draw(st.lists(st.integers(1, 30_000), min_size=3, max_size=3)))
    return PurchasePolicy(
        version="p",
        min_net_margin=_brl(draw(st.integers(0, 10_000))),
        min_net_margin_percent=Decimal(draw(st.integers(0, 100))),
        max_per_purchase=_brl(caps[0]),
        max_per_day=_brl(caps[1]),
        max_per_month=_brl(caps[2]),
        allowed_retailers=frozenset({"kabum"}),
        repeat_window=WINDOW,
        timezone=BRT,
    )


@given(
    policy=_policies_with_margins(),
    product=st.integers(0, 2),
    price_cents=st.integers(1, 50_000),
    resale_cents=st.integers(1, 100_000),
    store=st.sampled_from(("kabum", "shopee", None)),
    level=st.sampled_from(tuple(ReliabilityLevel)),
    source=st.sampled_from(_SOURCE_POOL),
    market=st.sampled_from((MARKET_BR, MARKET_US)),
    classification=st.sampled_from((PROMOTION, PRICE_BUG)),
    quantity=st.sampled_from((1, 0, 2)),
    capital=st.integers(0, 60_000),
    prior=st.lists(
        st.tuples(st.integers(0, 2), st.integers(1, 15_000), st.integers(0, 5 * 24 * 60)),
        max_size=3,
    ),
    promotion_group_sources=st.frozensets(st.sampled_from(("group-a", "group-b", "other"))),
)
def test_shadow_waives_only_seller_and_only_for_listed_group_sources(
    policy: PurchasePolicy,
    product: int,
    price_cents: int,
    resale_cents: int,
    store: str | None,
    level: ReliabilityLevel,
    source: str,
    market: Market,
    classification: OfferClassification,
    quantity: int,
    capital: int,
    prior: list[tuple[int, int, int]],
    promotion_group_sources: frozenset[str],
) -> None:
    found = _custom_opportunity(
        product=product,
        price_cents=price_cents,
        resale_cents=resale_cents,
        store=store,
        level=level,
        source=source,
        market=market,
    )
    seller_before = found.seller
    records = tuple(
        PurchaseRecord(
            str(p_id),
            ProductKey(ProductKeyKind.NATIVE, f"kabum:{p_id}"),
            _brl(p_cents),
            START - timedelta(minutes=age),
        )
        for p_id, p_cents, age in prior
    )
    state = PurchaseState(_brl(capital), records)
    strict = policy.decide(found, classification, state, now=START, quantity=quantity)
    shadow = policy.decide_shadow(
        found,
        classification,
        state,
        now=START,
        promotion_group_sources=promotion_group_sources,
        quantity=quantity,
    )
    assert found.seller == seller_before
    assert shadow.cost == strict.cost
    assert shadow.policy_version == strict.policy_version
    assert shadow.decided_at == strict.decided_at
    if source in promotion_group_sources:
        expected_failed = tuple(r for r in strict.failed_rules if r != PurchaseRule.SELLER)
        assert shadow.failed_rules == expected_failed
        assert PurchaseRule.SELLER not in shadow.failed_rules
        assert shadow.accepted == (not expected_failed)
    else:
        assert shadow == strict


_SHADOW_ARRIVALS = st.lists(
    st.tuples(
        st.integers(0, 9),
        st.integers(1, 12_000),
        st.integers(0, 15 * 24 * 60),
        st.sampled_from(tuple(ReliabilityLevel)),
        st.sampled_from(("group-a", "direct", "Group-A")),
    ),
    max_size=40,
)


@given(
    _policies(),
    st.integers(0, 60_000),
    _SHADOW_ARRIVALS,
    st.frozensets(st.sampled_from(("group-a", "group-b"))),
)
def test_shadow_sequence_never_exceeds_a_cap_or_accepts_unlisted_unverified_seller(
    policy: PurchasePolicy,
    capital: int,
    arrivals: list[tuple[int, int, int, ReliabilityLevel, str]],
    promotion_group_sources: frozenset[str],
) -> None:
    state = PurchaseState(_brl(capital))
    for product, cents, minute, level, source in sorted(arrivals, key=lambda a: a[2]):
        now = START + timedelta(minutes=minute)
        found = _custom_opportunity(
            product=product,
            price_cents=cents,
            resale_cents=cents * 2,
            store="kabum",
            level=level,
            source=source,
            market=MARKET_BR,
        )
        decision = policy.decide_shadow(
            found,
            PROMOTION,
            state,
            now=now,
            promotion_group_sources=promotion_group_sources,
        )
        if decision.accepted:
            assert level is ReliabilityLevel.VERIFIED or source in promotion_group_sources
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
