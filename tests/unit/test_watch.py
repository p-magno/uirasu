"""Unit tests for keyword WatchRule and WatchMatch (ADR 0068, issue #188)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.watch import WatchMatch, WatchRule, find_watch_matches

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 15, 3, 0, tzinfo=UTC)


def _offer(
    title: str,
    price: str = "369,00",
    *,
    store: str | None = "amazon",
    market=MARKET_BR,
) -> Offer:
    raw = RawOffer(
        title=title,
        price=price,
        source="example",
        observed_at=T0,
        url="https://www.amazon.com.br/dp/B0EXAMPLE1",
        store=store,
    )
    return OfferNormalizer(market).normalize(raw)


def _air_force_rule(**overrides: object) -> WatchRule:
    defaults: dict[str, object] = {
        "id": "air-force-1",
        "name": "Nike Air Force 1",
        "market": MARKET_BR,
        "required_words": ("nike", "air force", "1"),
        "excluded_words": ("infantil", "cadarco", "meia"),
        "destinations": ("roberto-dm",),
        "max_price": Money(Decimal("450.00"), "BRL"),
    }
    defaults.update(overrides)
    return WatchRule(**defaults)  # type: ignore[arg-type]


class TestWatchRuleMatching:
    def test_matches_whole_words_ignoring_accents_and_case(self) -> None:
        rule = _air_force_rule()
        offer = _offer("Tênis NIKE Air Force 1 '07 SE Masculino", "369,00")
        assert rule.matches(offer, niche="fashion") is True

    def test_rejects_substring_false_positive_like_corsair_force(self) -> None:
        rule = _air_force_rule(required_words=("air force",), max_price=None)
        offer = _offer("SSD Corsair Force MP600 PRO XT 1TB", "1799,90")
        assert rule.matches(offer, niche="hardware") is False
        assert rule.matches(_offer("Nike", "299,00"), niche="fashion") is False

    def test_rejects_when_an_excluded_word_matches(self) -> None:
        rule = _air_force_rule()
        assert rule.matches(_offer("Tênis Nike Air Force 1 Infantil", "299,00")) is False
        assert rule.matches(_offer("Cadarço para Nike Air Force 1", "19,90")) is False

    def test_enforces_max_price_inclusive(self) -> None:
        rule = _air_force_rule(max_price=Money(Decimal("400.00"), "BRL"))
        assert rule.matches(_offer("Tênis Nike Air Force 1", "400,00")) is True
        assert rule.matches(_offer("Tênis Nike Air Force 1", "400,01")) is False

    def test_enforces_optional_niche_and_retailer_filters(self) -> None:
        rule = _air_force_rule(
            niches=frozenset({"fashion"}),
            retailers=frozenset({"amazon", "kabum"}),
        )
        offer = _offer("Tênis Nike Air Force 1", "350,00", store="amazon")
        assert rule.matches(offer, niche="fashion") is True
        assert rule.matches(offer, niche="hardware") is False
        assert rule.matches(offer, niche=None) is False
        other_store = _offer("Tênis Nike Air Force 1", "350,00", store="shopee")
        assert rule.matches(other_store, niche="fashion") is False

    def test_rejects_different_market(self) -> None:
        rule = _air_force_rule(max_price=None)
        us_offer = _offer("Nike Air Force 1 '07", "90.00", market=MARKET_US)
        assert rule.matches(us_offer) is False

    def test_find_watch_matches_preserves_rule_order(self) -> None:
        first = _air_force_rule(id="rule-a", name="Air Force")
        second = _air_force_rule(id="rule-b", name="Qualquer Nike", required_words=("nike",))
        third = _air_force_rule(id="rule-c", required_words=("adidas",))
        offer = _offer("Tênis Nike Air Force 1 '07", "299,00")
        matches = find_watch_matches(offer, (first, second, third), niche="fashion")
        assert [m.rule.id for m in matches] == ["rule-a", "rule-b"]
        assert all(m.offer == offer for m in matches)


class TestWatchRuleValidation:
    @pytest.mark.parametrize(
        ("field_name", "value"),
        [
            ("id", "Bad ID"),
            ("name", "   "),
            ("market", "BR"),
            ("required_words", ()),
            ("required_words", "nike"),
            ("required_words", ("",)),
            ("required_words", ("---",)),
            ("excluded_words", "infantil"),
            ("destinations", ()),
            ("destinations", "roberto-dm"),
            ("destinations", ("roberto-dm", "roberto-dm")),
            ("max_price", Money(Decimal("0.00"), "BRL")),
            ("max_price", Money(Decimal("100.00"), "USD")),
            ("max_price", "450.00"),
            ("niches", "fashion"),
            ("retailers", "nike"),
        ],
    )
    def test_rejects_invalid_rule_fields(self, field_name: str, value: object) -> None:
        with pytest.raises(ValueError, match=r".+"):
            _air_force_rule(**{field_name: value})

    def test_rejects_wrong_types_in_matches_and_watch_match(self) -> None:
        rule = _air_force_rule()
        offer = _offer("Tênis Nike Air Force 1")
        with pytest.raises(TypeError):
            rule.matches("not-an-offer")  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            find_watch_matches("not-an-offer", (rule,))  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            WatchMatch("not-a-rule", offer)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            WatchMatch(rule, "not-an-offer")  # type: ignore[arg-type]
