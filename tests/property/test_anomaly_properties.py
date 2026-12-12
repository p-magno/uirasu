"""Property tests for the price anomaly detector (issue #32)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from uirasu.domain.anomaly import AnomalyRules, detect_anomaly
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.ports.price_history import PriceObservation

pytestmark = pytest.mark.property
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
SELLER = SellerReliability(ReliabilityLevel.VERIFIED, "x")
OFFER = OfferNormalizer(MARKET_BR).normalize(
    RawOffer(
        title="Fone",
        price="100,00",
        source="s",
        observed_at=T0,
        url="https://www.amazon.com.br/dp/B0JBL52000",
    )
)
AMOUNTS = st.decimals(min_value=Decimal("1.00"), max_value=Decimal("9999.99"), places=2)


def history(amounts: list[Decimal], *, bug: bool = False) -> list[PriceObservation]:
    return [
        PriceObservation(OFFER.product_key, Money(a, "BRL"), T0 - timedelta(days=i + 1), "s", bug)
        for i, a in enumerate(amounts)
    ]


@given(st.lists(AMOUNTS, min_size=3, max_size=30), st.lists(AMOUNTS, max_size=10))
def test_price_bugs_never_change_the_verdict(clean: list[Decimal], bugs: list[Decimal]) -> None:
    rules = AnomalyRules(Decimal("30"), 3)
    alone = detect_anomaly(OFFER, history(clean), rules, SELLER)
    contaminated = detect_anomaly(OFFER, history(clean) + history(bugs, bug=True), rules, SELLER)
    assert alone == contaminated


@given(st.lists(AMOUNTS, min_size=1, max_size=30), st.integers(1, 40))
def test_it_abstains_below_min_samples(clean: list[Decimal], min_samples: int) -> None:
    assume(len(clean) < min_samples)
    assert (
        detect_anomaly(OFFER, history(clean), AnomalyRules(Decimal("1"), min_samples), SELLER)
        is None
    )


@given(st.lists(AMOUNTS, min_size=3, max_size=30), st.permutations(range(30)))
def test_the_order_of_history_never_matters(clean: list[Decimal], order: list[int]) -> None:
    rules = AnomalyRules(Decimal("30"), 3)
    shuffled = [history(clean)[i] for i in order if i < len(clean)]
    assert detect_anomaly(OFFER, shuffled, rules, SELLER) == detect_anomaly(
        OFFER, history(clean), rules, SELLER
    )


@given(
    st.lists(AMOUNTS, min_size=3, max_size=30),
    st.decimals(min_value=Decimal("1"), max_value=Decimal("99"), places=1),
)
def test_a_reported_anomaly_always_clears_the_threshold(
    clean: list[Decimal], threshold: Decimal
) -> None:
    anomaly = detect_anomaly(OFFER, history(clean), AnomalyRules(threshold, 3), SELLER)
    if anomaly is not None:
        assert anomaly.drop_percent >= threshold
        assert anomaly.median.amount > OFFER.price.amount


@given(
    st.lists(AMOUNTS, min_size=3, max_size=20),
    st.lists(AMOUNTS, max_size=10),
    st.lists(st.integers(0, 10_000), max_size=10),
)
def test_other_currencies_and_present_or_future_prices_never_change_the_verdict(
    clean: list[Decimal], dollars: list[Decimal], minutes_after: list[int]
) -> None:
    rules = AnomalyRules(Decimal("30"), 3)
    noise = [
        PriceObservation(OFFER.product_key, Money(a, "USD"), T0 - timedelta(days=1), "s")
        for a in dollars
    ] + [
        PriceObservation(
            OFFER.product_key, Money(Decimal("1.00"), "BRL"), T0 + timedelta(minutes=m), "s"
        )
        for m in minutes_after
    ]
    assert detect_anomaly(OFFER, history(clean) + noise, rules, SELLER) == detect_anomaly(
        OFFER, history(clean), rules, SELLER
    )
