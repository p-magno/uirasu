"""Unit tests for historical price anomaly detection (issue #32, ADR 0004, ADR 0005)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from uirasu.domain.anomaly import AnomalyRules, detect_anomaly
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.product_key import ProductKey
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.ports.price_history import PriceObservation

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
RULES = AnomalyRules(min_drop_percent=Decimal("30"), min_samples=3)
VERIFIED = SellerReliability(ReliabilityLevel.VERIFIED, "official store")
CAUTION = SellerReliability(ReliabilityLevel.CAUTION, "rating below floor")


def offer(price: str, minutes: int = 0) -> Offer:
    return OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title="Fone JBL Tune 520BT",
            price=price,
            source="example",
            observed_at=T0 + timedelta(minutes=minutes),
            url="https://www.amazon.com.br/dp/B0JBL52000",
        )
    )


KEY = offer("1,00").product_key


def seen(
    amount: str, days_ago: int, *, bug: bool = False, currency: str = "BRL"
) -> PriceObservation:
    return PriceObservation(
        KEY, Money(Decimal(amount), currency), T0 - timedelta(days=days_ago), "example", bug
    )


HISTORY = [seen("299.90", 30), seen("289.90", 20), seen("309.90", 10)]  # median 299.90


@pytest.mark.unit
class TestDetection:
    def test_a_steep_drop_below_the_clean_median_is_an_anomaly(self) -> None:
        anomaly = detect_anomaly(offer("199,90"), HISTORY, RULES, VERIFIED)
        assert anomaly is not None
        assert anomaly.median == Money(Decimal("299.90"), "BRL")
        assert anomaly.samples == 3
        assert anomaly.drop_percent.quantize(Decimal("0.01")) == Decimal("33.34")
        assert anomaly.automatic_alert

    def test_a_drop_below_the_threshold_is_not(self) -> None:
        assert detect_anomaly(offer("249,90"), HISTORY, RULES, VERIFIED) is None

    def test_exactly_at_the_threshold_is_an_anomaly(self) -> None:
        # 30% below 299.90 is 209.93.
        assert detect_anomaly(offer("209,93"), HISTORY, RULES, VERIFIED) is not None
        assert detect_anomaly(offer("209,94"), HISTORY, RULES, VERIFIED) is None

    def test_too_little_clean_history_abstains(self) -> None:
        assert detect_anomaly(offer("9,90"), HISTORY[:2], RULES, VERIFIED) is None

    def test_price_bugs_never_enter_the_median(self) -> None:
        contaminated = [*HISTORY, seen("9.90", 5, bug=True), seen("8.90", 4, bug=True)]
        anomaly = detect_anomaly(offer("199,90"), contaminated, RULES, VERIFIED)
        assert anomaly is not None
        assert anomaly.median == Money(Decimal("299.90"), "BRL")  # the bugs were left out

    def test_bugs_do_not_count_as_samples(self) -> None:
        thin = [*HISTORY[:2], seen("9.90", 5, bug=True)]
        assert detect_anomaly(offer("9,90"), thin, RULES, VERIFIED) is None

    def test_other_currencies_never_mix(self) -> None:
        mixed = [*HISTORY[:2], seen("59.90", 5, currency="USD")]
        assert detect_anomaly(offer("9,90"), mixed, RULES, VERIFIED) is None

    def test_other_products_and_later_observations_are_ignored(self) -> None:
        later = [*HISTORY[:2], seen("299.90", -1)]  # observed after the offer
        assert detect_anomaly(offer("9,90"), later, RULES, VERIFIED) is None
        other = offer("1,00")
        other_key = (
            OfferNormalizer(MARKET_BR)
            .normalize(
                RawOffer(
                    title="Outro",
                    price="1,00",
                    source="x",
                    observed_at=T0,
                    url="https://www.amazon.com.br/dp/B0OTHER000",
                )
            )
            .product_key
        )
        foreign = [
            PriceObservation(other_key, Money(Decimal("100"), "BRL"), T0 - timedelta(days=1), "x")
        ] * 3
        assert detect_anomaly(other, foreign, RULES, VERIFIED) is None

    def test_an_observation_at_the_same_instant_is_not_history(self) -> None:
        same_time = PriceObservation(KEY, Money(Decimal("309.90"), "BRL"), T0, "other-source")
        assert detect_anomaly(offer("9,90"), [*HISTORY[:2], same_time], RULES, VERIFIED) is None

    def test_an_even_number_of_samples_uses_the_mean_of_the_middle_two(self) -> None:
        four = [*HISTORY, seen("319.90", 5)]  # 289.90, 299.90, 309.90, 319.90 -> 304.90
        anomaly = detect_anomaly(offer("99,90"), four, RULES, VERIFIED)
        assert anomaly is not None
        assert anomaly.median == Money(Decimal("304.90"), "BRL")

    def test_a_caution_seller_keeps_the_anomaly_without_an_automatic_alert(self) -> None:
        anomaly = detect_anomaly(offer("199,90"), HISTORY, RULES, CAUTION)
        assert anomaly is not None
        assert not anomaly.automatic_alert

    def test_a_zero_median_abstains(self) -> None:
        @dataclass(frozen=True)
        class Sample:  # any object with the Observation fields; this one allows a zero price
            product_key: ProductKey
            price: Money
            observed_at: datetime
            exclude_from_baseline: bool = False

        zeros = [Sample(KEY, Money(Decimal(0), "BRL"), T0 - timedelta(days=d)) for d in (3, 2, 1)]
        assert detect_anomaly(offer("1,00"), zeros, RULES, VERIFIED) is None


@pytest.mark.unit
class TestValidation:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"min_drop_percent": 30}, "Decimal"),
            ({"min_drop_percent": Decimal("NaN")}, "Decimal"),
            ({"min_drop_percent": Decimal("0")}, "between"),
            ({"min_drop_percent": Decimal("100")}, "between"),
            ({"min_samples": 0}, "min_samples"),
            ({"min_samples": True}, "min_samples"),
        ],
    )
    def test_invalid_rules(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {"min_drop_percent": Decimal("30"), "min_samples": 3}
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            AnomalyRules(**base)  # type: ignore[arg-type]

    def test_argument_types(self) -> None:
        with pytest.raises(TypeError, match="Offer"):
            detect_anomaly("offer", HISTORY, RULES, VERIFIED)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="AnomalyRules"):
            detect_anomaly(offer("1,00"), HISTORY, "rules", VERIFIED)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="SellerReliability"):
            detect_anomaly(offer("1,00"), HISTORY, RULES, "verified")  # type: ignore[arg-type]
