"""Unit tests for the Great Deal policy (issue #106, ADR 0030)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from uirasu.domain.classification import OfferClassification, OfferKind
from uirasu.domain.great_deal import (
    CommunitySignalRules,
    GreatDealPolicy,
    GreatDealReason,
    PriceDropRules,
    SourceComment,
    TargetPrice,
)
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.product_key import ProductKey, ProductKeyKind, title_signature
from uirasu.ports.price_history import PriceObservation

T0 = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
PROMO = OfferClassification(OfferKind.PROMOTION)
BUG = OfferClassification(OfferKind.POSSIBLE_PRICE_BUG, reasons=("pricing-error signal 'bug'",))
WORDS = ("comprei", "peguei", "pedido feito")
COMMUNITY = CommunitySignalRules(WORDS, min_purchase_comments=2, window_minutes=15)
PS5 = TargetPrice(
    id="ps5",
    name="PlayStation 5",
    market=MARKET_BR,
    product_keys=frozenset(
        {
            ProductKey(ProductKeyKind.NATIVE, "amazon:B0CL5KNB9M"),
            ProductKey(ProductKeyKind.TITLE, title_signature("Console PlayStation 5 Slim")),
        }
    ),
    max_price=Money(Decimal("1500.00"), "BRL"),
)
POLICY = GreatDealPolicy(targets=(PS5,), community=COMMUNITY)


def offer(title: str, price: str, url: str | None = None) -> Offer:
    return OfferNormalizer(MARKET_BR).normalize(
        RawOffer(title=title, price=price, source="example", observed_at=T0, url=url)
    )


def said(minutes: float, text: str) -> SourceComment:
    return SourceComment(T0 + timedelta(minutes=minutes), text)


ORDINARY = offer("Mouse Logitech G203", "99,90")


@pytest.mark.unit
class TestTargetPrice:
    @pytest.mark.parametrize("price", ["1.500,00", "1.499,99", "1"])
    def test_at_or_below_the_target_by_native_id(self, price: str) -> None:
        ps5 = offer("PS5 Slim", price, url="https://www.amazon.com.br/dp/B0CL5KNB9M")
        verdict = POLICY.evaluate(ps5, PROMO)
        assert verdict.reason is GreatDealReason.TARGET_PRICE
        assert verdict.is_great_deal
        assert "PlayStation 5" in verdict.detail

    def test_title_alias_matches_a_linkless_post(self) -> None:
        verdict = POLICY.evaluate(offer("Console PlayStation 5 Slim", "1.450,00"), PROMO)
        assert verdict.reason is GreatDealReason.TARGET_PRICE

    def test_above_the_target_is_not_a_great_deal(self) -> None:
        verdict = POLICY.evaluate(offer("Console PlayStation 5 Slim", "1.500,01"), PROMO)
        assert not verdict.is_great_deal
        assert verdict.reason is None

    def test_an_unlisted_product_never_matches(self) -> None:
        assert not POLICY.evaluate(offer("Xbox Series S", "10,00"), PROMO).is_great_deal

    def test_another_market_never_matches(self) -> None:
        us = OfferNormalizer(MARKET_US).normalize(
            RawOffer(title="Console PlayStation 5 Slim", price="$400", source="x", observed_at=T0)
        )
        assert not PS5.reached_by(us)


@pytest.mark.unit
class TestPriceBug:
    def test_a_possible_price_bug_is_a_great_deal_at_once(self) -> None:
        verdict = POLICY.evaluate(ORDINARY, BUG)
        assert verdict.reason is GreatDealReason.PRICE_BUG
        assert verdict.detail == "pricing-error signal 'bug'"

    def test_a_target_price_is_reported_before_a_bug(self) -> None:
        verdict = POLICY.evaluate(offer("Console PlayStation 5 Slim", "10,00"), BUG)
        assert verdict.reason is GreatDealReason.TARGET_PRICE


@pytest.mark.unit
class TestCommunitySignal:
    def test_two_purchase_comments_within_the_window(self) -> None:
        comments = [said(1, "Comprei 2!"), said(3, "nada aqui"), said(14, "PEGUEI também")]
        verdict = POLICY.evaluate(ORDINARY, PROMO, comments)
        assert verdict.reason is GreatDealReason.COMMUNITY_SIGNAL
        assert verdict.detail == "2 purchase comments within 15 minutes"

    def test_one_comment_is_not_enough(self) -> None:
        assert not POLICY.evaluate(ORDINARY, PROMO, [said(1, "comprei")]).is_great_deal

    @pytest.mark.parametrize("minutes", [15.01, 60, -0.5])
    def test_comments_outside_the_window_do_not_count(self, minutes: float) -> None:
        comments = [said(1, "comprei"), said(minutes, "peguei")]
        assert not POLICY.evaluate(ORDINARY, PROMO, comments).is_great_deal

    def test_the_window_edge_counts(self) -> None:
        comments = [said(0, "comprei"), said(15, "peguei")]
        assert POLICY.evaluate(ORDINARY, PROMO, comments).is_great_deal

    @pytest.mark.parametrize(
        ("text", "purchase"),
        [
            ("comprei", True),
            ("Já COMPREI o meu", True),
            ("pedido feito, valeu", True),
            ("peguei 3 kkk", True),
            ("não comprei, acabou", False),
            ("Não. Comprei sim", True),  # the negation ends with its clause
            ("nao, comprei", True),
            ("nem comprei", False),
            ("nao peguei", False),
            ("comprei-o", True),
            ("compreide", False),  # whole words only
            ("o pedido foi feito", False),  # a phrase must be contiguous
            ("acabou", False),
        ],
    )
    def test_what_counts_as_a_purchase_comment(self, text: str, purchase: bool) -> None:
        assert COMMUNITY.is_purchase(text) is purchase

    def test_one_comment_with_two_words_counts_once(self) -> None:
        assert COMMUNITY.purchase_comments(T0, [said(1, "comprei e peguei")]) == 1

    def test_without_community_rules_only_targets_and_bugs_count(self) -> None:
        policy = GreatDealPolicy(targets=(), community=None)
        comments = [said(1, "comprei"), said(2, "comprei")]
        assert not policy.evaluate(ORDINARY, PROMO, comments).is_great_deal
        assert policy.evaluate(ORDINARY, BUG).is_great_deal


@pytest.mark.unit
class TestValidation:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"id": "Bad Id"}, "identifier"),
            ({"name": " "}, "name"),
            ({"market": "BR"}, "Market"),
            ({"product_keys": frozenset()}, "at least one"),
            (
                {"product_keys": ProductKey(ProductKeyKind.NATIVE, "amazon:B0CL5KNB9M")},
                "collection",
            ),
            ({"product_keys": frozenset({"amazon:B0"})}, "at least one ProductKey"),
            ({"max_price": Money(Decimal("0"), "BRL")}, "positive"),
            ({"max_price": "1500"}, "positive"),
            ({"max_price": Money(Decimal("1500"), "USD")}, "BRL"),
        ],
    )
    def test_invalid_target(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "id": "ps5",
            "name": "PS5",
            "market": MARKET_BR,
            "product_keys": PS5.product_keys,
            "max_price": Money(Decimal("1500"), "BRL"),
        }
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            TargetPrice(**base)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"purchase_words": "comprei"}, "not one string"),
            ({"purchase_words": ()}, "at least one"),
            ({"purchase_words": ("!!",)}, "no letters"),
            ({"purchase_words": (3,)}, "no letters"),
            ({"min_purchase_comments": 0}, "min_purchase_comments"),
            ({"min_purchase_comments": True}, "min_purchase_comments"),
            ({"window_minutes": 1.5}, "window_minutes"),
        ],
    )
    def test_invalid_community_rules(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "purchase_words": WORDS,
            "min_purchase_comments": 2,
            "window_minutes": 15,
        }
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            CommunitySignalRules(**base)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"targets": ("ps5",)}, "TargetPrice values"),
            ({"targets": (PS5, PS5)}, "unique"),
            ({"community": "rules"}, "CommunitySignalRules"),
        ],
    )
    def test_invalid_policy(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {"targets": (), "community": None}
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            GreatDealPolicy(**base)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("posted_at", "text"),
        [(datetime(2026, 12, 12), "comprei"), (T0, None)],
    )
    def test_invalid_comment(self, posted_at: datetime, text: object) -> None:
        with pytest.raises(ValueError, match=r"posted_at|text"):
            SourceComment(posted_at, text)  # type: ignore[arg-type]

    def test_evaluate_checks_its_arguments(self) -> None:
        with pytest.raises(TypeError, match="Offer"):
            POLICY.evaluate("offer", PROMO)  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="OfferClassification"):
            POLICY.evaluate(ORDINARY, "promotion")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="SourceComment"):
            POLICY.evaluate(ORDINARY, PROMO, ["comprei"])  # type: ignore[list-item]


@pytest.mark.unit
class TestPostTime:
    def test_the_window_starts_at_the_post_not_at_observation(self) -> None:
        late = OfferNormalizer(MARKET_BR).normalize(
            RawOffer(
                title="Mouse Logitech G203",
                price="99,90",
                source="example",
                observed_at=T0 + timedelta(minutes=5),
            )
        )
        comments = [said(2, "comprei"), said(4, "peguei")]
        assert not POLICY.evaluate(late, PROMO, comments).is_great_deal
        assert POLICY.evaluate(late, PROMO, comments, posted_at=T0).is_great_deal
        assert not POLICY.evaluate(
            late, PROMO, [said(1, "comprei"), said(16, "peguei")], posted_at=T0
        ).is_great_deal

    def test_comment_times_in_another_timezone_compare_correctly(self) -> None:
        brasilia = timezone(timedelta(hours=-3))
        comments = [
            SourceComment(datetime(2026, 12, 12, 9, 1, tzinfo=brasilia), "comprei"),
            SourceComment(datetime(2026, 12, 12, 9, 14, tzinfo=brasilia), "peguei"),
        ]
        assert POLICY.evaluate(ORDINARY, PROMO, comments).is_great_deal

    @pytest.mark.parametrize("posted_at", [datetime(2026, 12, 12), "12:00"])
    def test_post_time_must_be_aware(self, posted_at: object) -> None:
        with pytest.raises(ValueError, match="posted_at"):
            POLICY.evaluate(ORDINARY, PROMO, posted_at=posted_at)  # type: ignore[arg-type]


@pytest.mark.unit
class TestPriceDrop:
    """ADR 0069: a price this far below the Product's own history is a Great Deal."""

    RULES = PriceDropRules(min_drop_percent=Decimal("25"), min_samples=3)
    DROP = GreatDealPolicy(targets=(), community=None, price_drop=RULES)
    COOLER = "https://www.kabum.com.br/produto/900002/water-cooler"

    def seen(self, amount: str, days_ago: int, *, bug: bool = False) -> PriceObservation:
        key = offer("x", "1", url=self.COOLER).product_key
        return PriceObservation(
            key, Money(Decimal(amount), "BRL"), T0 - timedelta(days=days_ago), "example", bug
        )

    def history(self) -> list[PriceObservation]:
        return [self.seen("299.90", 30), self.seen("289.90", 20), self.seen("309.90", 10)]

    @pytest.mark.parametrize("price", ["224,92", "199,90", "1"])
    def test_at_or_beyond_the_drop_is_a_great_deal(self, price: str) -> None:
        verdict = self.DROP.evaluate(
            offer("Cooler", price, self.COOLER), PROMO, history=self.history()
        )
        assert verdict.reason is GreatDealReason.PRICE_DROP
        assert "median 299.90 of 3 earlier prices" in verdict.detail

    @pytest.mark.parametrize("price", ["224,93", "289,90", "399,90"])
    def test_a_smaller_drop_is_not(self, price: str) -> None:
        verdict = self.DROP.evaluate(
            offer("Cooler", price, self.COOLER), PROMO, history=self.history()
        )
        assert not verdict.is_great_deal

    def test_exactly_at_the_threshold_is_a_great_deal(self) -> None:
        round_history = [self.seen(a, d) for a, d in (("300", 30), ("290", 20), ("310", 10))]
        exact = self.DROP.evaluate(
            offer("Cooler", "225,00", self.COOLER), PROMO, history=round_history
        )
        above = self.DROP.evaluate(
            offer("Cooler", "225,01", self.COOLER), PROMO, history=round_history
        )
        assert (exact.reason, above.reason) == (GreatDealReason.PRICE_DROP, None)

    def test_too_little_history_abstains(self) -> None:
        verdict = self.DROP.evaluate(
            offer("Cooler", "9,90", self.COOLER), PROMO, history=self.history()[:2]
        )
        assert not verdict.is_great_deal

    def test_price_bugs_and_later_prices_never_enter_the_median(self) -> None:
        noisy = [
            *self.history()[:2],
            self.seen("9.90", 5, bug=True),
            PriceObservation(
                self.history()[0].product_key, Money(Decimal("999"), "BRL"), T0, "other", False
            ),
        ]
        verdict = self.DROP.evaluate(offer("Cooler", "99,90", self.COOLER), PROMO, history=noisy)
        assert not verdict.is_great_deal  # only 2 clean earlier prices

    def test_another_products_history_does_not_count(self) -> None:
        verdict = self.DROP.evaluate(offer("Mouse", "9,90"), PROMO, history=self.history())
        assert not verdict.is_great_deal

    def test_without_the_rules_no_history_is_read(self) -> None:
        verdict = POLICY.evaluate(
            offer("Cooler", "9,90", self.COOLER), PROMO, history=self.history()
        )
        assert not verdict.is_great_deal

    def test_a_price_mark_is_not_a_great_deal_by_itself(self) -> None:
        # The mark never gives the Offer a place it would not have (ADR 0117).
        marked = OfferClassification(OfferKind.PROMOTION, ("x",), marked_by_price=True)
        assert not POLICY.evaluate(ORDINARY, marked).is_great_deal
        real_drop = self.DROP.evaluate(
            offer("Cooler", "99,90", self.COOLER), marked, history=self.history()
        )
        assert real_drop.reason is GreatDealReason.PRICE_DROP

    def test_a_price_bug_keeps_its_own_reason(self) -> None:
        verdict = self.DROP.evaluate(
            offer("Cooler", "9,90", self.COOLER), BUG, history=self.history()
        )
        assert verdict.reason is GreatDealReason.PRICE_BUG

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"min_drop_percent": Decimal("0"), "min_samples": 3},
            {"min_drop_percent": Decimal("100"), "min_samples": 3},
            {"min_drop_percent": Decimal("NaN"), "min_samples": 3},
            {"min_drop_percent": 25, "min_samples": 3},
            {"min_drop_percent": Decimal("25"), "min_samples": 0},
            {"min_drop_percent": Decimal("25"), "min_samples": True},
            {"min_drop_percent": Decimal("25"), "min_samples": 3, "lookback_days": 0},
        ],
    )
    def test_invalid_rules(self, kwargs: dict[str, object]) -> None:
        with pytest.raises(ValueError, match="must be"):
            PriceDropRules(**kwargs)  # type: ignore[arg-type]

    def test_the_policy_checks_its_rules(self) -> None:
        with pytest.raises(ValueError, match="price_drop"):
            GreatDealPolicy(targets=(), community=None, price_drop="25%")  # type: ignore[arg-type]
