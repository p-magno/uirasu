"""Unit tests for the Purchase Policy: one group per rule (issue #66, ADR 0017)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from uirasu.domain.classification import OfferClassification, OfferKind
from uirasu.domain.money import MARKET_BR, MARKET_US, CurrencyMismatchError, Market, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.purchase_policy import (
    PurchaseDecision,
    PurchasePolicy,
    PurchaseRecord,
    PurchaseRule,
    PurchaseState,
)
from uirasu.domain.resale import CuratedItem, ResaleOpportunity, net_margin
from uirasu.domain.seller import ReliabilityLevel, SellerReliability

pytestmark = pytest.mark.unit

BRT = timezone(timedelta(hours=-3))
NOW = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
AMAZON = ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")
KABUM = ProductKey(ProductKeyKind.NATIVE, "kabum:123456")
OTHER = ProductKey(ProductKeyKind.NATIVE, "kabum:999")
PROMOTION = OfferClassification(OfferKind.PROMOTION)
PRICE_BUG = OfferClassification(OfferKind.POSSIBLE_PRICE_BUG, ("price error",))


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


def policy(**changes: object) -> PurchasePolicy:
    base: dict[str, object] = {
        "version": "test-1",
        "min_net_margin": brl("20"),
        "min_net_margin_percent": Decimal("10"),
        "max_per_purchase": brl("100"),
        "max_per_day": brl("150"),
        "max_per_month": brl("300"),
        "allowed_retailers": frozenset({"amazon", "kabum"}),
        "repeat_window": timedelta(days=30),
        "timezone": BRT,
    }
    return PurchasePolicy(**(base | changes))  # type: ignore[arg-type]


def opportunity(
    price: str = "80",
    *,
    resale: str = "130",
    key: ProductKey = AMAZON,
    store: str | None = "amazon",
    level: ReliabilityLevel = ReliabilityLevel.VERIFIED,
    market: Market = MARKET_BR,
) -> ResaleOpportunity:
    zero = Money(Decimal(0), market.currency)
    item = CuratedItem(
        id="ssd",
        name="SSD 1TB",
        market=market,
        product_keys=frozenset({AMAZON, KABUM}),
        expected_resale_price=Money(Decimal(resale), market.currency),
        shipping_cost=zero,
        marketplace_fee_percent=Decimal(0),
        marketplace_fee_fixed=zero,
        min_net_margin=zero,
    )
    cost = Money(Decimal(price), market.currency)
    offer = Offer("SSD 1TB", cost, market, key, "example", NOW, store=store)
    return ResaleOpportunity(item, offer, net_margin(item, cost), SellerReliability(level, "test"))


def bought(
    amount: str, at: datetime, key: ProductKey = OTHER, item_id: str = "another-item"
) -> PurchaseRecord:
    return PurchaseRecord(item_id, key, brl(amount), at)


def decide(
    found: ResaleOpportunity | None = None,
    *purchases: PurchaseRecord,
    rules: PurchasePolicy | None = None,
    capital: str = "1000",
    classification: OfferClassification = PROMOTION,
    now: datetime = NOW,
    quantity: int = 1,
) -> PurchaseDecision:
    return (rules or policy()).decide(
        found or opportunity(),
        classification,
        PurchaseState(brl(capital), purchases),
        now=now,
        quantity=quantity,
    )


def test_accepts_when_every_rule_passes_and_records_the_facts() -> None:
    decision = decide()
    assert decision.accepted
    assert decision == PurchaseDecision((), brl("80"), "test-1", NOW)


@pytest.mark.parametrize(
    ("resale", "price", "failed"),
    [
        ("100", "80", ()),  # exactly 20.00
        ("99.99", "80", (PurchaseRule.MARGIN_AMOUNT,)),
    ],
)
def test_minimum_margin_amount(resale: str, price: str, failed: tuple[PurchaseRule, ...]) -> None:
    assert decide(opportunity(price, resale=resale)).failed_rules == failed


@pytest.mark.parametrize(
    ("resale", "failed"),
    [
        ("104", ()),  # exactly 30% of 80
        ("103.99", (PurchaseRule.MARGIN_PERCENT,)),
    ],
)
def test_minimum_margin_percent(resale: str, failed: tuple[PurchaseRule, ...]) -> None:
    rules = policy(min_net_margin_percent=Decimal(30))
    assert decide(opportunity(resale=resale), rules=rules).failed_rules == failed


def test_cap_per_purchase_includes_its_limit() -> None:
    assert decide(opportunity("100", resale="200")).accepted
    assert decide(opportunity("100.01", resale="200")).failed_rules == (
        PurchaseRule.CAP_PER_PURCHASE,
    )


def test_cap_per_day_counts_what_was_bought_today() -> None:
    assert decide(None, bought("70", NOW)).accepted
    assert decide(None, bought("70.01", NOW)).failed_rules == (PurchaseRule.CAP_PER_DAY,)


def test_the_day_follows_the_policy_time_zone() -> None:
    # 01:00 UTC on the 23rd is still the 22nd in Brazil.
    before_midnight = datetime(2026, 12, 23, 1, 0, tzinfo=UTC)
    assert decide(None, bought("100", before_midnight)).accepted
    assert not decide(None, bought("100", before_midnight), rules=policy(timezone=UTC)).accepted
    # And a purchase of that same evening counts for a decision made after midnight UTC.
    evening = datetime(2026, 12, 22, 20, 0, tzinfo=UTC)
    late = decide(None, bought("100", evening), now=before_midnight)
    assert late.failed_rules == (PurchaseRule.CAP_PER_DAY,)


def test_cap_per_month_counts_the_calendar_month() -> None:
    first = datetime(2026, 12, 1, 12, 0, tzinfo=BRT)
    assert decide(None, bought("220", first)).accepted
    assert decide(None, bought("220.01", first)).failed_rules == (PurchaseRule.CAP_PER_MONTH,)
    assert decide(None, bought("300", first - timedelta(days=1))).accepted
    assert decide(None, bought("300", first.replace(year=2025))).accepted


def test_available_capital_includes_its_limit() -> None:
    assert decide(capital="80").accepted
    assert decide(capital="79.99").failed_rules == (PurchaseRule.AVAILABLE_CAPITAL,)


@pytest.mark.parametrize("store", ["shopee", None])
def test_retailer_must_be_allowed(store: str | None) -> None:
    assert decide(opportunity(store=store)).failed_rules == (PurchaseRule.RETAILER,)


@pytest.mark.parametrize("level", [ReliabilityLevel.CAUTION, ReliabilityLevel.UNREPORTED])
def test_seller_must_be_verified(level: ReliabilityLevel) -> None:
    assert decide(opportunity(level=level)).failed_rules == (PurchaseRule.SELLER,)


def test_possible_price_bug_is_never_bought() -> None:
    assert decide(classification=PRICE_BUG).failed_rules == (PurchaseRule.PRICE_BUG,)
    marked = OfferClassification(OfferKind.PROMOTION, ("low price",), marked_by_price=True)
    assert decide(classification=marked).failed_rules == (PurchaseRule.PRICE_BUG,)


@pytest.mark.parametrize("key", [AMAZON, KABUM])
def test_same_product_is_not_bought_twice_in_the_window_even_in_another_store(
    key: ProductKey,
) -> None:
    window = timedelta(days=30)
    inside = bought("1", NOW - window + timedelta(seconds=1), key)
    assert decide(None, inside).failed_rules == (PurchaseRule.REPEAT,)
    assert decide(None, bought("1", NOW - window, key)).accepted


def test_repeat_also_reads_the_key_of_the_offer() -> None:
    found = opportunity(key=OTHER)  # matched by a title alias, so the item does not list it
    assert decide(found, bought("1", NOW)).failed_rules == (PurchaseRule.REPEAT,)


def test_repeat_knows_an_item_first_bought_through_a_title_alias() -> None:
    # The first Offer had only a title key, which the item does not list; the next has the store's.
    by_alias = bought("1", NOW, OTHER, item_id="ssd")
    assert decide(opportunity(key=AMAZON), by_alias).failed_rules == (PurchaseRule.REPEAT,)


def test_the_repeat_window_measures_elapsed_time_across_a_clock_change() -> None:
    new_york = ZoneInfo("America/New_York")
    before = datetime(2026, 3, 7, 12, 0, tzinfo=new_york)
    after = datetime(2026, 3, 8, 12, 0, tzinfo=new_york)  # 23 hours later
    rules = policy(repeat_window=timedelta(hours=24), timezone=new_york)
    decision = decide(None, bought("1", before, AMAZON), rules=rules, now=after)
    assert decision.failed_rules == (PurchaseRule.REPEAT,)


def test_a_purchase_dated_in_the_future_still_blocks_a_repeat() -> None:
    ahead = bought("1", NOW + timedelta(days=60), AMAZON)
    assert decide(None, ahead).failed_rules == (PurchaseRule.REPEAT,)


def test_the_margin_is_computed_from_the_current_price() -> None:
    found = opportunity("80", resale="105")
    dearer = replace(found, offer=replace(found.offer, price=brl("100")))  # its margin is stale
    assert decide(dearer).failed_rules == (PurchaseRule.MARGIN_AMOUNT, PurchaseRule.MARGIN_PERCENT)


@pytest.mark.parametrize("quantity", [0, 2, -1, True])
def test_quantity_is_one(quantity: int) -> None:
    assert decide(quantity=quantity).failed_rules == (PurchaseRule.QUANTITY,)


def test_another_currency_is_rejected_without_comparing_amounts() -> None:
    assert decide(opportunity(market=MARKET_US)).failed_rules == (PurchaseRule.CURRENCY,)


def test_a_decision_names_every_failed_rule_in_a_fixed_order() -> None:
    found = opportunity("500", resale="501", store=None, level=ReliabilityLevel.CAUTION)
    decision = decide(
        found, bought("1", NOW, AMAZON), capital="1", classification=PRICE_BUG, quantity=2
    )
    assert not decision.accepted
    assert decision.failed_rules == tuple(r for r in PurchaseRule if r != PurchaseRule.CURRENCY)


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"version": " "}, ValueError),
        ({"version": 1}, ValueError),
        ({"min_net_margin": Decimal(1)}, TypeError),
        ({"max_per_day": Money(Decimal(150), "USD")}, CurrencyMismatchError),
        ({"min_net_margin": brl("-1")}, ValueError),
        ({"min_net_margin_percent": 10}, ValueError),
        ({"min_net_margin_percent": Decimal("NaN")}, ValueError),
        ({"min_net_margin_percent": Decimal(-1)}, ValueError),
        ({"max_per_purchase": brl("151")}, ValueError),
        ({"max_per_month": brl("149")}, ValueError),
        ({"allowed_retailers": "amazon"}, TypeError),
        ({"allowed_retailers": {" "}}, ValueError),
        ({"allowed_retailers": {1}}, ValueError),
        ({"repeat_window": timedelta(0)}, ValueError),
        ({"repeat_window": 30}, ValueError),
        ({"timezone": "America/Sao_Paulo"}, TypeError),
    ],
)
def test_policy_refuses_invalid_values(changes: dict[str, object], error: type[Exception]) -> None:
    with pytest.raises(error):
        policy(**changes)


def test_records_and_state_refuse_invalid_values() -> None:
    good = bought("1", NOW)
    with pytest.raises(ValueError, match="item_id"):
        replace(good, item_id=" ")
    with pytest.raises(TypeError):
        replace(good, product_key="amazon:1")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        replace(good, amount=1)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="greater than zero"):
        replace(good, amount=brl("0"))
    with pytest.raises(TypeError):
        replace(good, at="today")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="timezone-aware"):
        replace(good, at=datetime(2026, 12, 23))
    with pytest.raises(TypeError):
        PurchaseState(100)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        PurchaseState(brl("1"), ("x",))  # type: ignore[arg-type]
    with pytest.raises(CurrencyMismatchError):
        PurchaseState(Money(Decimal(1), "USD"), (good,))


def test_decide_refuses_wrong_inputs() -> None:
    state = PurchaseState(brl("100"))
    with pytest.raises(TypeError):
        policy().decide("buy it", PROMOTION, state, now=NOW)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        policy().decide(opportunity(), "fine", state, now=NOW)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        policy().decide(opportunity(), PROMOTION, None, now=NOW)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="timezone-aware"):
        policy().decide(opportunity(), PROMOTION, state, now=datetime(2026, 12, 23))
    dollars = PurchaseState(Money(Decimal(100), "USD"))
    with pytest.raises(CurrencyMismatchError):
        policy().decide(opportunity(), PROMOTION, dollars, now=NOW)


@pytest.mark.parametrize("level", [ReliabilityLevel.CAUTION, ReliabilityLevel.UNREPORTED])
def test_only_shadow_accepts_the_group_seller_without_changing_the_diagnosis(
    level: ReliabilityLevel,
) -> None:
    found = opportunity(level=level)
    decision = policy().decide_shadow(
        found,
        PROMOTION,
        PurchaseState(brl("100")),
        now=NOW,
        promotion_group_sources=frozenset({"example"}),
    )
    assert decision == PurchaseDecision((), brl("80"), "test-1", NOW)
    assert found.seller == SellerReliability(level, "test")
    assert decide(found).failed_rules == (PurchaseRule.SELLER,)


@pytest.mark.parametrize("sources", [frozenset(), frozenset({"example2", "Example"})])
def test_shadow_requires_an_exact_group_source(sources: frozenset[str]) -> None:
    for level in ReliabilityLevel:
        found = opportunity(level=level)
        assert policy().decide_shadow(
            found,
            PROMOTION,
            PurchaseState(brl("1000")),
            now=NOW,
            promotion_group_sources=sources,
        ) == decide(found)


def test_shadow_group_still_reports_every_other_failure() -> None:
    found = opportunity("500", resale="501", store=None, level=ReliabilityLevel.CAUTION)
    state = PurchaseState(brl("1"), (bought("1", NOW, AMAZON),))
    decision = policy().decide_shadow(
        found,
        PRICE_BUG,
        state,
        now=NOW,
        quantity=2,
        promotion_group_sources=frozenset({"example"}),
    )
    assert decision.failed_rules == tuple(
        r for r in PurchaseRule if r not in (PurchaseRule.CURRENCY, PurchaseRule.SELLER)
    )


def test_shadow_group_still_rejects_another_currency() -> None:
    found = opportunity(level=ReliabilityLevel.CAUTION, market=MARKET_US)
    decision = policy().decide_shadow(
        found,
        PROMOTION,
        PurchaseState(brl("1000")),
        now=NOW,
        promotion_group_sources=frozenset({"example"}),
    )
    assert not decision.accepted
    assert decision.failed_rules == (PurchaseRule.CURRENCY,)


def test_shadow_rejects_a_string_that_would_match_a_source_by_substring() -> None:
    with pytest.raises(TypeError, match="promotion_group_sources"):
        policy().decide_shadow(
            opportunity(level=ReliabilityLevel.CAUTION),
            PROMOTION,
            PurchaseState(brl("100")),
            now=NOW,
            promotion_group_sources="example2",  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "sources",
    [
        frozenset({""}),
        frozenset({"   "}),
        frozenset({None}),
        frozenset({123}),
        frozenset({" promo-group "}),
        frozenset({"promo-group "}),
        frozenset({" promo-group"}),
        frozenset({"example", " promo-group "}),
    ],
)
def test_shadow_rejects_invalid_group_source_ids(sources: frozenset[object]) -> None:
    with pytest.raises(ValueError, match="promotion_group_sources"):
        policy().decide_shadow(
            opportunity(level=ReliabilityLevel.CAUTION),
            PROMOTION,
            PurchaseState(brl("100")),
            now=NOW,
            promotion_group_sources=sources,  # type: ignore[arg-type]
        )
