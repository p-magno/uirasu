"""Unit tests for three-level Seller Reliability (issue #21, ADR 0005)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.config import load_config
from uirasu.domain.seller import (
    ReliabilityLevel,
    SellerInfo,
    SellerReliability,
    SellerThresholds,
    evaluate_seller,
)

VERIFIED, CAUTION, UNREPORTED = (
    ReliabilityLevel.VERIFIED,
    ReliabilityLevel.CAUTION,
    ReliabilityLevel.UNREPORTED,
)
FLOORS = SellerThresholds(
    first_party_sellers=frozenset({"Amazon.com.br"}),
    min_rating=Decimal("4.5"),
    min_sales=100,
)
EXAMPLES = Path(__file__).resolve().parents[2] / "config" / "examples"


def level(seller: SellerInfo | None, thresholds: SellerThresholds = FLOORS) -> ReliabilityLevel:
    return evaluate_seller(seller, thresholds).level


@pytest.mark.unit
class TestVerified:
    """First-party sellers, official stores, or metrics meeting every floor."""

    @pytest.mark.parametrize("name", ["Amazon.com.br", "  amazon.COM.br ", "Amazon.com.br\n"])
    def test_first_party_seller_ignores_case_and_spaces(self, name: str) -> None:
        result = evaluate_seller(SellerInfo(name=name), FLOORS)
        assert result.level is VERIFIED
        assert result.reason.startswith("sold by the retailer itself")

    def test_first_party_wins_even_with_bad_metrics(self) -> None:
        seller = SellerInfo(name="Amazon.com.br", rating=Decimal("1.0"), sales=0)
        assert level(seller) is VERIFIED

    def test_official_store(self) -> None:
        assert evaluate_seller(SellerInfo(official_store=True), FLOORS) == SellerReliability(
            VERIFIED, "official store"
        )

    def test_official_store_can_be_refused_per_retailer(self) -> None:
        strict = SellerThresholds(min_rating=Decimal("4.5"), official_store_is_verified=False)
        seller = SellerInfo(official_store=True, rating=Decimal("4.0"))
        assert level(seller, strict) is CAUTION

    @pytest.mark.parametrize(
        ("rating", "sales"),
        [(Decimal("4.5"), 100), (Decimal("4.50"), 101), (Decimal("5"), 10_000)],
    )
    def test_metrics_at_or_above_every_floor(self, rating: Decimal, sales: int) -> None:
        result = evaluate_seller(SellerInfo(name="Loja X", rating=rating, sales=sales), FLOORS)
        assert result == SellerReliability(
            VERIFIED, "the reported seller metrics meet their floors (rating, sales)"
        )
        assert result.allows_automatic_resale_alert

    def test_only_configured_floors_are_checked(self) -> None:
        rating_only = SellerThresholds(min_rating=Decimal("4.0"))
        assert level(SellerInfo(rating=Decimal("4.0"), sales=0), rating_only) is VERIFIED
        sales_only = SellerThresholds(min_sales=50)
        assert level(SellerInfo(sales=50, rating=Decimal(0)), sales_only) is VERIFIED


@pytest.mark.unit
class TestCaution:
    """A reported metric below its floor, with the reason (a missing metric is skipped)."""

    def test_rating_just_below_the_floor(self) -> None:
        result = evaluate_seller(SellerInfo(rating=Decimal("4.49"), sales=500), FLOORS)
        assert result == SellerReliability(CAUTION, "rating 4.49 below floor 4.5")
        assert not result.allows_automatic_resale_alert

    def test_sales_just_below_the_floor(self) -> None:
        result = evaluate_seller(SellerInfo(rating=Decimal("4.9"), sales=99), FLOORS)
        assert result == SellerReliability(CAUTION, "99 sales below floor 100")

    def test_both_reasons_are_reported(self) -> None:
        result = evaluate_seller(SellerInfo(rating=Decimal("3"), sales=10), FLOORS)
        assert result.reason == "rating 3 below floor 4.5; 10 sales below floor 100"

    def test_a_reported_metric_below_its_floor_with_the_other_missing(self) -> None:
        assert evaluate_seller(SellerInfo(rating=Decimal("4.2")), FLOORS) == SellerReliability(
            CAUTION, "rating 4.2 below floor 4.5"
        )

    def test_official_store_false_is_not_a_reason_by_itself(self) -> None:
        seller = SellerInfo(official_store=False, rating=Decimal("4.9"), sales=500)
        assert level(seller) is VERIFIED


@pytest.mark.unit
class TestUnreported:
    """No usable seller data is unreported: never caution, never discarded."""

    def test_no_seller_at_all(self) -> None:
        result = evaluate_seller(None, FLOORS)
        assert result.level is UNREPORTED
        assert "check the seller before buying" in result.reason
        assert result.allows_automatic_resale_alert

    @pytest.mark.parametrize(
        "seller",
        [
            SellerInfo(),
            SellerInfo(name="Loja X"),
            SellerInfo(name="  "),
            SellerInfo(official_store=False),
        ],
    )
    def test_seller_without_metrics(self, seller: SellerInfo) -> None:
        result = evaluate_seller(seller, FLOORS)
        assert result.level is UNREPORTED
        assert "no seller metrics" in result.reason

    def test_reported_metrics_without_a_configured_floor(self) -> None:
        rating_floor_only = SellerThresholds(min_rating=Decimal("4.5"))
        result = evaluate_seller(SellerInfo(sales=500), rating_floor_only)
        assert result.level is UNREPORTED
        assert "have no configured floor" in result.reason

    def test_metrics_but_no_floors_configured(self) -> None:
        result = evaluate_seller(SellerInfo(rating=Decimal("4.9"), sales=500), SellerThresholds())
        assert result.level is UNREPORTED
        assert "no seller floors are configured" in result.reason


@pytest.mark.unit
class TestValidation:
    """Seller data and thresholds refuse impossible values."""

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"name": 7},
            {"rating": 4.5},
            {"rating": Decimal("5.1")},
            {"rating": Decimal("-0.1")},
            {"rating": Decimal("NaN")},
            {"sales": -1},
            {"sales": True},
            {"sales": "100"},
            {"official_store": "yes"},
        ],
    )
    def test_invalid_seller_info(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError, match="must be"):
            SellerInfo(**kwargs)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"min_rating": 4.5},
            {"min_rating": Decimal(6)},
            {"min_rating": Decimal("-0.1")},
            {"min_rating": Decimal("NaN")},
            {"min_sales": -1},
            {"min_sales": False},
            {"official_store_is_verified": "false"},
            {"first_party_sellers": "Amazon.com.br"},
            {"first_party_sellers": frozenset({1})},
            {"first_party_sellers": None},
        ],
    )
    def test_invalid_thresholds(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError, match="must be"):
            SellerThresholds(**kwargs)  # type: ignore[arg-type]

    def test_wrong_argument_types(self) -> None:
        with pytest.raises(TypeError):
            evaluate_seller(SellerInfo(), "floors")  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            evaluate_seller({"name": "x"}, FLOORS)  # type: ignore[arg-type]


@pytest.mark.unit
class TestFromConfiguration:
    """sellers.toml defaults and per-retailer overrides become domain thresholds."""

    def test_example_thresholds(self) -> None:
        sellers = load_config(EXAMPLES).sellers
        amazon = sellers.thresholds_for("amazon")
        assert amazon == SellerThresholds(
            first_party_sellers=frozenset({"amazon.com.br"}),
            min_rating=Decimal("4.7"),
            min_sales=500,
        )
        assert level(SellerInfo(name="Amazon.com.br"), amazon) is VERIFIED
        assert level(SellerInfo(rating=Decimal("4.6"), sales=900), amazon) is CAUTION
        mercado_livre = sellers.thresholds_for("mercado_livre")  # overrides only min_sales
        assert (mercado_livre.min_rating, mercado_livre.min_sales) == (Decimal("4.5"), 1000)
        assert sellers.thresholds_for(None) == sellers.thresholds_for("some-store")
        unknown = sellers.thresholds_for("some-store")
        assert (unknown.min_rating, unknown.min_sales, unknown.first_party_sellers) == (
            Decimal("4.5"),
            100,
            frozenset(),
        )


@pytest.mark.unit
class TestBoundaries:
    """The 0-5 rating scale and the sales floor accept their exact limits."""

    @pytest.mark.parametrize("rating", [Decimal(0), Decimal(5)])
    def test_rating_limits_are_valid(self, rating: Decimal) -> None:
        assert SellerInfo(rating=rating).rating == rating
        assert SellerThresholds(min_rating=rating).min_rating == rating

    def test_zero_sales_and_zero_floor_are_valid(self) -> None:
        assert SellerInfo(sales=0).sales == 0
        assert level(SellerInfo(sales=0), SellerThresholds(min_sales=0)) is VERIFIED

    def test_inner_spaces_in_first_party_names_are_collapsed(self) -> None:
        floors = SellerThresholds(first_party_sellers=frozenset({"Loja   Oficial"}))
        assert level(SellerInfo(name="loja oficial"), floors) is VERIFIED
        assert level(SellerInfo(name="Loja\tOficial"), floors) is VERIFIED


@pytest.mark.unit
class TestOwnerDecisionsAdr0026:
    """a1, b1, c3 chosen by the owner on 2026-12-11."""

    def test_a1_official_store_badge_wins_over_bad_metrics(self) -> None:
        seller = SellerInfo(
            name="Brand Official", official_store=True, rating=Decimal("1.5"), sales=0
        )
        assert evaluate_seller(seller, FLOORS) == SellerReliability(VERIFIED, "official store")

    def test_b1_first_party_seller_wins_over_bad_metrics(self) -> None:
        seller = SellerInfo(name="Amazon.com.br", rating=Decimal("1.0"), sales=0)
        assert level(seller) is VERIFIED

    @pytest.mark.parametrize(
        ("seller", "checked"),
        [
            (SellerInfo(name="Good Store", rating=Decimal("4.9")), "rating"),
            (SellerInfo(name="Good Store", sales=1000), "sales"),
        ],
    )
    def test_c3_a_missing_metric_is_skipped(self, seller: SellerInfo, checked: str) -> None:
        assert evaluate_seller(seller, FLOORS) == SellerReliability(
            VERIFIED, f"the reported seller metrics meet their floors ({checked})"
        )


@pytest.mark.unit
def test_first_party_sellers_generator_is_read_once() -> None:
    floors = SellerThresholds(first_party_sellers=(n for n in ["Amazon.com.br"]))  # type: ignore[arg-type]
    assert floors.first_party_sellers == frozenset({"amazon.com.br"})
    assert level(SellerInfo(name="Amazon.com.br"), floors) is VERIFIED
