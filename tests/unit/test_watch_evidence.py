"""Unit tests for comparable variant price evidence (ADR 0083, issue #211)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from uirasu.domain.great_deal import PriceDropRules
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.watch_evidence import (
    DEFAULT_DISPLAY_DAYS,
    DEFAULT_PRICE_DROP_RULES,
    PriceDropEvidence,
    PriceSummary,
    VariantIdentity,
    VariantObservation,
    evaluate_price_drop,
    summarize_variant,
    summarize_variants,
)
from uirasu.ports.price_history import PriceObservation

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
KEY = ProductKey(ProductKeyKind.NATIVE, "amazon:B0WATCH211")
OTHER_KEY = ProductKey(ProductKeyKind.NATIVE, "kabum:211000")
BR = VariantIdentity(
    family="Air Force 1",
    market=MARKET_BR,
    condition="new",
    size="42",
    edition="07",
    color="white",
)


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def observation(
    amount: str,
    at: datetime,
    *,
    key: ProductKey = KEY,
    source: str = "example",
    bug: bool = False,
    currency: str = "BRL",
) -> PriceObservation:
    return PriceObservation(
        product_key=key,
        price=Money(Decimal(amount), currency),
        observed_at=at,
        source=source,
        exclude_from_baseline=bug,
    )


def entry(
    observation_or_amount: PriceObservation | str,
    at: datetime | None = None,
    *,
    variant: VariantIdentity = BR,
    key: ProductKey = KEY,
    source: str = "example",
    bug: bool = False,
    currency: str = "BRL",
) -> VariantObservation:
    if isinstance(observation_or_amount, PriceObservation):
        observed = observation_or_amount
    else:
        observed = observation(
            observation_or_amount,
            T0 if at is None else at,
            key=key,
            source=source,
            bug=bug,
            currency=currency,
        )
    return VariantObservation(variant, observed)


def hours_ago(hours: float) -> datetime:
    return T0 - timedelta(hours=hours)


class TestVariantIdentity:
    def test_normalizes_text_and_preserves_comparable_fields(self) -> None:
        variant = VariantIdentity(
            family="  NIKE   Air Fôrce 1 ",
            market=MARKET_BR,
            condition=" NEW ",
            size=" 42 ",
            edition=" 07 Edição ",
            color=" Branco ",
        )
        assert variant == VariantIdentity(
            family="nike air force 1",
            market=MARKET_BR,
            condition="new",
            size="42",
            edition="07 edicao",
            color="branco",
        )
        assert variant.currency == "BRL"
        assert variant.family == "nike air force 1"

    def test_market_condition_size_edition_and_color_are_distinct(self) -> None:
        base = VariantIdentity("air force 1", MARKET_BR, "new", "42", "07", "white")
        assert base != VariantIdentity("air force 1", MARKET_BR, "used", "42", "07", "white")
        assert base != VariantIdentity("air force 1", MARKET_BR, "new", "43", "07", "white")
        assert base != VariantIdentity("air force 1", MARKET_BR, "new", "42", "08", "white")
        assert base != VariantIdentity("air force 1", MARKET_BR, "new", "42", "07", "black")
        assert base != VariantIdentity("air force 1", MARKET_US, "new", "42", "07", "white")
        assert base != VariantIdentity("other model", MARKET_BR, "new", "42", "07", "white")

    def test_unknown_color_is_never_equal_to_a_known_color(self) -> None:
        unknown = VariantIdentity("air force 1", MARKET_BR, "new", "42", "07", None)
        white = VariantIdentity("air force 1", MARKET_BR, "new", "42", "07", "white")
        assert unknown != white
        assert unknown == VariantIdentity("air force 1", MARKET_BR, "new", "42", "07", None)
        assert unknown.color is None

    def test_optional_attributes_default_to_unknown(self) -> None:
        variant = VariantIdentity("air force 1", MARKET_BR, "new")
        assert variant.size is None
        assert variant.edition is None
        assert variant.color is None

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"family": ""}, "family"),
            ({"family": "  "}, "family"),
            ({"family": 3}, "family"),
            ({"market": "BR"}, "market"),
            ({"condition": ""}, "condition"),
            ({"condition": None}, "condition"),
            ({"size": ""}, "size"),
            ({"edition": " "}, "edition"),
            ({"color": 1}, "color"),
        ],
    )
    def test_rejects_invalid_identity(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "family": "air force 1",
            "market": MARKET_BR,
            "condition": "new",
        }
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            VariantIdentity(**base)  # type: ignore[arg-type]


class TestVariantObservation:
    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"variant": "BR"}, "variant"),
            ({"observation": SimpleNamespace(product_key="key")}, "product_key"),
            (
                {
                    "observation": SimpleNamespace(
                        product_key=KEY,
                        price=Money(Decimal("0"), "BRL"),
                        observed_at=T0,
                        source="example",
                        exclude_from_baseline=False,
                    )
                },
                "positive",
            ),
            (
                {
                    "observation": SimpleNamespace(
                        product_key=KEY,
                        price=brl("10"),
                        observed_at=T0.replace(tzinfo=None),
                        source="example",
                        exclude_from_baseline=False,
                    )
                },
                "timezone-aware",
            ),
            (
                {
                    "observation": SimpleNamespace(
                        product_key=KEY,
                        price=brl("10"),
                        observed_at=T0,
                        source=" ",
                        exclude_from_baseline=False,
                    )
                },
                "source",
            ),
            (
                {
                    "observation": SimpleNamespace(
                        product_key=KEY,
                        price=brl("10"),
                        observed_at=T0,
                        source="example",
                        exclude_from_baseline=1,
                    )
                },
                "exclude_from_baseline",
            ),
        ],
    )
    def test_rejects_invalid_entry(self, changes: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "variant": BR,
            "observation": observation("10", T0),
        }
        base.update(changes)
        with pytest.raises(ValueError, match=message):
            VariantObservation(**base)  # type: ignore[arg-type]


class TestPriceSummary:
    def test_full_window_has_median_minimum_sample_and_complete_coverage(self) -> None:
        observations = [
            entry(str(Decimal("100") + Decimal(day)), T0 - timedelta(days=day)) for day in range(45)
        ]
        summary = summarize_variant(BR, observations, as_of=T0)
        assert isinstance(summary, PriceSummary)
        assert summary.variant == BR
        assert DEFAULT_DISPLAY_DAYS == 45
        assert summary.window_days == 45
        assert summary.window_start == T0 - timedelta(days=45)
        assert summary.window_end == T0
        assert summary.sample_count == 45
        assert summary.median == brl("122")
        assert summary.minimum == brl("100")
        assert summary.covered_days == 45
        assert summary.is_partial is False
        assert summary.has_evidence is True

    def test_even_sample_uses_the_exact_middle_average(self) -> None:
        observations = [
            entry("40", hours_ago(1)),
            entry("10", hours_ago(2)),
            entry("30", hours_ago(3)),
            entry("20", hours_ago(4)),
        ]
        summary = summarize_variant(BR, observations, as_of=T0)
        assert summary.median == brl("25")
        assert summary.minimum == brl("10")
        assert summary.sample_count == 4
        assert summary.covered_days == 1
        assert summary.is_partial is True

    def test_empty_sample_has_no_statistics_and_is_partial(self) -> None:
        summary = summarize_variant(BR, [], as_of=T0)
        assert summary.sample_count == 0
        assert summary.median is None
        assert summary.minimum is None
        assert summary.covered_days == 0
        assert summary.is_partial is True
        assert summary.has_evidence is False

    def test_partial_window_reports_only_observed_days(self) -> None:
        observations = [
            entry("100", T0 - timedelta(days=day), source=f"shop-{day}") for day in range(10)
        ]
        summary = summarize_variant(BR, observations, as_of=T0)
        assert summary.sample_count == 10
        assert summary.covered_days == 10
        assert summary.is_partial is True

    def test_boundary_instants_are_inclusive_and_future_is_excluded(self) -> None:
        start = T0 - timedelta(days=45)
        observations = [
            entry("1", start - timedelta(microseconds=1)),  # just before the window
            entry("10", start),  # window start, included
            entry("20", T0),  # as_of, included
            entry("30", T0 + timedelta(microseconds=1)),  # future, excluded
        ]
        summary = summarize_variant(BR, observations, as_of=T0)
        assert summary.sample_count == 2
        assert summary.median == brl("15")
        assert summary.minimum == brl("10")
        assert summary.covered_days == 2

    def test_timezone_offsets_compare_as_instants(self) -> None:
        from datetime import timezone

        minus_three = timezone(timedelta(hours=-3))
        observed = (T0 - timedelta(days=1)).astimezone(minus_three)
        summary = summarize_variant(BR, [entry("50", observed)], as_of=T0.astimezone(minus_three))
        assert summary.sample_count == 1
        assert summary.median == brl("50")
        assert summary.covered_days == 1

    def test_flagged_price_bug_is_excluded_and_clean_outliers_do_not_skew_median(self) -> None:
        observations = [
            entry("100", hours_ago(1)),
            entry("100", hours_ago(2), source="other"),
            entry("100", hours_ago(3), source="third"),
            entry("1", hours_ago(4), bug=True),
            entry("10000", hours_ago(5)),
        ]
        summary = summarize_variant(BR, observations, as_of=T0)
        assert summary.sample_count == 4
        assert summary.median == brl("100")
        assert summary.minimum == brl("100")

    def test_exact_repeated_records_count_once(self) -> None:
        first = entry("100", hours_ago(1))
        same = entry(observation("100", hours_ago(1)))
        summary = summarize_variant(BR, [first, same, entry("200", hours_ago(2))], as_of=T0)
        assert summary.sample_count == 2
        assert summary.covered_days == 1
        assert summary.median == brl("150")

    def test_different_sources_at_the_same_instant_are_distinct_observations(self) -> None:
        observations = [
            entry("100", hours_ago(1), source="example"),
            entry("200", hours_ago(1), source="other"),
        ]
        summary = summarize_variant(BR, observations, as_of=T0)
        assert summary.sample_count == 2
        assert summary.median == brl("150")
        assert summary.covered_days == 1

    def test_currency_mismatch_is_excluded(self) -> None:
        observations = [
            entry("100", hours_ago(1)),
            entry(observation("999", hours_ago(2), currency="USD")),
        ]
        summary = summarize_variant(BR, observations, as_of=T0)
        assert summary.sample_count == 1
        assert summary.median == brl("100")
        assert summary.minimum == brl("100")

    def test_unknown_color_is_summarized_separately(self) -> None:
        unknown = VariantIdentity("air force 1", MARKET_BR, "new", "42", "07", None)
        observations = [
            entry("100", hours_ago(1), variant=BR),
            entry("200", hours_ago(1), variant=unknown),
        ]
        white_summary = summarize_variant(BR, observations, as_of=T0)
        unknown_summary = summarize_variant(unknown, observations, as_of=T0)
        assert white_summary.sample_count == 1
        assert white_summary.median == brl("100")
        assert unknown_summary.sample_count == 1
        assert unknown_summary.median == brl("200")

    def test_other_conditions_sizes_editions_and_markets_are_not_comparable(self) -> None:
        other = VariantIdentity("air force 1", MARKET_BR, "new", "43", "07", "white")
        observations = [
            entry("100", hours_ago(1)),
            entry("200", hours_ago(1), variant=other),
        ]
        summary = summarize_variant(BR, observations, as_of=T0)
        assert summary.sample_count == 1
        assert summary.median == brl("100")

    def test_equivalent_listings_across_product_keys_share_the_variant_summary(self) -> None:
        observations = [
            entry("100", hours_ago(1), key=KEY),
            entry("200", hours_ago(2), key=OTHER_KEY),
        ]
        summary = summarize_variant(BR, observations, as_of=T0)
        assert summary.sample_count == 2
        assert summary.median == brl("150")
        assert summary.minimum == brl("100")

    def test_summarize_variants_groups_and_sorts_variants_separately(self) -> None:
        unknown = VariantIdentity("air force 1", MARKET_BR, "new", "42", "07", None)
        other = VariantIdentity("air max 1", MARKET_BR, "new", "42", "07", "white")
        observations = [
            entry("200", hours_ago(1), variant=other),
            entry("100", hours_ago(1), variant=BR),
            entry("300", hours_ago(1), variant=unknown),
        ]
        summaries = summarize_variants(observations, as_of=T0)
        assert [summary.variant.family for summary in summaries] == [
            "air force 1",
            "air force 1",
            "air max 1",
        ]
        assert [summary.median for summary in summaries] == [brl("300"), brl("100"), brl("200")]

    def test_display_period_selector_changes_only_the_summary_window(self) -> None:
        observations = [
            entry("100", T0 - timedelta(days=day), source=f"shop-{day}") for day in (0, 5, 10, 44)
        ]
        default = summarize_variant(BR, observations, as_of=T0)
        week = summarize_variant(BR, observations, as_of=T0, days=7)
        month = summarize_variant(BR, observations, as_of=T0, days=30)
        assert default.window_days == 45
        assert default.sample_count == 4
        assert week.window_days == 7
        assert week.sample_count == 2
        assert week.window_start == T0 - timedelta(days=7)
        assert month.window_days == 30
        assert month.sample_count == 3
        assert month.is_partial is True

    @pytest.mark.parametrize("days", [0, -1, True, "45", 1.5, None])
    def test_rejects_invalid_display_period(self, days: object) -> None:
        with pytest.raises(ValueError, match="days"):
            summarize_variant(BR, [], as_of=T0, days=days)  # type: ignore[arg-type]

    @pytest.mark.parametrize("as_of", [datetime(2026, 12, 17), "2026-12-17"])
    def test_rejects_invalid_as_of(self, as_of: object) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            summarize_variant(BR, [], as_of=as_of)  # type: ignore[arg-type]

    def test_rejects_wrong_types(self) -> None:
        with pytest.raises(ValueError, match="variant"):
            summarize_variant("BR", [], as_of=T0)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="VariantObservation"):
            summarize_variant(BR, ["bad"], as_of=T0)  # type: ignore[list-item]
        with pytest.raises(TypeError, match="VariantObservation"):
            summarize_variants(["bad"], as_of=T0)  # type: ignore[list-item]


class TestPriceDropEvidence:
    def test_default_rules_match_adr_0069_and_adr_0083(self) -> None:
        assert isinstance(DEFAULT_PRICE_DROP_RULES, PriceDropRules)
        assert DEFAULT_PRICE_DROP_RULES.min_drop_percent == Decimal("25")
        assert DEFAULT_PRICE_DROP_RULES.min_samples == 3
        assert DEFAULT_PRICE_DROP_RULES.lookback_days == 90

    def test_exactly_25_percent_drop_qualifies_with_three_clean_samples(self) -> None:
        candidate = entry("75", T0)
        history = [
            entry("100", T0 - timedelta(days=60), source="shop-60"),
            entry("100", T0 - timedelta(days=70), source="shop-70"),
            entry("100", T0 - timedelta(days=80), source="shop-80"),
        ]
        found = evaluate_price_drop(candidate, history)
        assert isinstance(found, PriceDropEvidence)
        assert found.candidate == candidate
        assert found.median == brl("100")
        assert found.drop_percent == Decimal("25")
        assert found.samples == 3
        assert found.lookback_days == 90

    @pytest.mark.parametrize(
        ("price", "qualifies"), [("75", True), ("74.99", True), ("75.01", False)]
    )
    def test_drop_threshold_is_inclusive(self, price: str, qualifies: bool) -> None:
        candidate = entry(price, T0)
        history = [
            entry("100", T0 - timedelta(days=day), source=f"shop-{day}") for day in (10, 20, 30)
        ]
        assert (evaluate_price_drop(candidate, history) is not None) is qualifies

    def test_scarcity_abstains_below_three_clean_prices(self) -> None:
        candidate = entry("50", T0)
        two = [
            entry("100", T0 - timedelta(days=1)),
            entry("100", T0 - timedelta(days=2), source="second"),
        ]
        assert evaluate_price_drop(candidate, two) is None
        three = [*two, entry("100", T0 - timedelta(days=3), source="shop-3")]
        assert evaluate_price_drop(candidate, three) is not None

    def test_price_bugs_currency_mismatch_and_other_variants_do_not_enter_baseline(self) -> None:
        candidate = entry("50", T0)
        other_color = VariantIdentity("air force 1", MARKET_BR, "new", "42", "07", "black")
        history = [
            entry("100", T0 - timedelta(days=10), bug=True),
            entry(observation("100", T0 - timedelta(days=20), currency="USD")),
            entry("100", T0 - timedelta(days=30), variant=other_color),
        ]
        assert evaluate_price_drop(candidate, history) is None

    def test_same_product_key_is_required_even_for_an_equivalent_variant(self) -> None:
        candidate = entry("50", T0)
        history = [entry("100", T0 - timedelta(days=day), key=OTHER_KEY) for day in (10, 20, 30)]
        assert evaluate_price_drop(candidate, history) is None

    def test_future_and_same_instant_observations_are_not_earlier(self) -> None:
        candidate = entry("50", T0)
        history = [
            entry("100", T0),
            entry("100", T0 + timedelta(microseconds=1)),
            entry("100", T0 + timedelta(days=10)),
        ]
        assert evaluate_price_drop(candidate, history) is None

    def test_90_day_boundary_is_inclusive_lower_and_exclusive_upper(self) -> None:
        candidate = entry("50", T0)
        at_start = entry("100", T0 - timedelta(days=90))
        before_start = entry("100", T0 - timedelta(days=90, microseconds=1))
        just_before = entry("100", T0 - timedelta(microseconds=1), source="last")
        assert evaluate_price_drop(candidate, [at_start, at_start, before_start]) is None
        found = evaluate_price_drop(
            candidate,
            [at_start, entry("100", T0 - timedelta(days=80), source="shop-80"), just_before],
        )
        assert found is not None
        assert found.samples == 3

    def test_exact_repeated_baseline_records_count_once(self) -> None:
        candidate = entry("50", T0)
        first = entry("100", T0 - timedelta(days=10))
        repeated = entry(observation("100", T0 - timedelta(days=10)))
        assert evaluate_price_drop(candidate, [first, repeated, first]) is None

    def test_flagged_candidate_is_never_a_promotion_signal(self) -> None:
        candidate = entry("50", T0, bug=True)
        history = [
            entry("100", T0 - timedelta(days=day), source=f"shop-{day}") for day in (10, 20, 30)
        ]
        assert evaluate_price_drop(candidate, history) is None

    def test_candidate_currency_must_match_the_variant_market(self) -> None:
        candidate = entry(observation("50", T0, currency="USD"))
        history = [
            entry("100", T0 - timedelta(days=day), source=f"shop-{day}") for day in (10, 20, 30)
        ]
        assert evaluate_price_drop(candidate, history) is None

    def test_baseline_currency_must_match_the_candidate(self) -> None:
        candidate = entry("50", T0)
        history = [
            entry(observation("100", T0 - timedelta(days=day), currency="USD"))
            for day in (10, 20, 30)
        ]
        assert evaluate_price_drop(candidate, history) is None

    def test_data_between_days_46_and_90_feeds_the_drop_but_not_the_45_day_summary(self) -> None:
        old = [entry("100", T0 - timedelta(days=day), source=f"shop-{day}") for day in (50, 70, 89)]
        candidate = entry("75", T0)
        summary = summarize_variant(BR, [*old, candidate], as_of=T0)
        assert summary.sample_count == 1
        assert summary.median == brl("75")
        assert summary.minimum == brl("75")
        assert summary.covered_days == 1
        assert summary.is_partial is True
        found = evaluate_price_drop(candidate, old)
        assert found is not None
        assert found.median == brl("100")
        assert found.drop_percent == Decimal("25")
        assert found.samples == 3

    def test_changing_display_period_does_not_change_the_drop_test(self) -> None:
        old = [entry("100", T0 - timedelta(days=day), source=f"shop-{day}") for day in (60, 70, 80)]
        candidate = entry("75", T0)
        all_observations = [*old, candidate]
        results = [
            evaluate_price_drop(candidate, all_observations)
            for days in (7, 30, 45, 90)
            for _summary in [summarize_variant(BR, all_observations, as_of=T0, days=days)]
        ]
        assert all(result is not None for result in results)
        assert {result.drop_percent for result in results if result is not None} == {Decimal("25")}
        assert {result.samples for result in results if result is not None} == {3}

    def test_custom_rules_are_honoured(self) -> None:
        rules = PriceDropRules(min_drop_percent=Decimal("20"), min_samples=2, lookback_days=30)
        candidate = entry("80", T0)
        at_start = entry("100", T0 - timedelta(days=30))
        too_old = entry("100", T0 - timedelta(days=30, microseconds=1))
        assert evaluate_price_drop(candidate, [at_start, too_old], rules=rules) is None
        found = evaluate_price_drop(
            candidate,
            [at_start, entry("100", T0 - timedelta(days=5), source="shop-5")],
            rules=rules,
        )
        assert found is not None
        assert found.samples == 2
        assert found.lookback_days == 30

    def test_rejects_wrong_types_and_ignores_other_input_order(self) -> None:
        candidate = entry("75", T0)
        history = [
            entry("100", T0 - timedelta(days=day), source=f"shop-{day}") for day in (10, 20, 30)
        ]
        with pytest.raises(TypeError, match="VariantObservation"):
            evaluate_price_drop("bad", history)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="PriceDropRules"):
            evaluate_price_drop(candidate, history, rules="25")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="VariantObservation"):
            evaluate_price_drop(candidate, ["bad"])  # type: ignore[list-item]
        forward = evaluate_price_drop(candidate, history)
        backward = evaluate_price_drop(candidate, list(reversed(history)))
        assert forward == backward


def test_reposts_across_days_do_not_create_samples_but_price_returns_do() -> None:
    rows = [entry("100", T0 - timedelta(days=d)) for d in (1, 3, 4)]
    assert summarize_variant(BR, rows, as_of=T0).sample_count == 1
    assert evaluate_price_drop(entry("75", T0), rows) is None
    rows.append(entry("110", T0 - timedelta(days=2)))
    summary = summarize_variant(BR, rows, as_of=T0)
    assert summary.sample_count == summary.covered_days == 3
    assert evaluate_price_drop(entry("75", T0), rows) is not None


def test_unknown_colors_cannot_pool_listings() -> None:
    unknown = VariantIdentity("shoe", MARKET_BR, "new", "42", "07")
    rows = [entry("100", T0, variant=unknown, key=k) for k in (KEY, OTHER_KEY)]
    assert not summarize_variant(unknown, rows, as_of=T0).has_evidence
    assert len(summarize_variants(rows, as_of=T0)) == 2
