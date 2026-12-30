"""Unit tests for Promotion vs. Possible Price Bug classification (issue #22, ADR 0005)."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.config import ConfigError, load_config
from uirasu.domain.classification import (
    OfferClassification,
    OfferKind,
    PriceBugRules,
    classify_offer,
)
from uirasu.domain.money import MARKET_BR, CurrencyMismatchError, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer

EXAMPLES = Path(__file__).resolve().parents[2] / "config" / "examples"
RULES = PriceBugRules(Decimal(60), ("bug", "promobug", "price error", "erro de preco"))
T0 = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def offer(price: str = "400,00", title: str = "SSD Kingston NV2 1TB", **extra: str) -> Offer:
    return OfferNormalizer(MARKET_BR).normalize(
        RawOffer(title=title, price=price, source="example", observed_at=T0, **extra)
    )


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


@pytest.mark.unit
class TestThresholdTrigger:
    """An extreme discount against the reference price makes a Possible Price Bug."""

    @pytest.mark.parametrize("price", ["400,00", "200,00", "160,01"])
    def test_below_the_threshold_is_a_promotion(self, price: str) -> None:
        result = classify_offer(offer(price), RULES, reference=brl("400.00"))
        assert result.kind is OfferKind.PROMOTION
        assert result.reasons == ()
        assert not result.exclude_from_baseline
        assert not result.is_possible_price_bug

    @pytest.mark.parametrize(("price", "discount"), [("160,00", "60.0"), ("40,00", "90.0")])
    def test_at_or_beyond_the_threshold_is_a_possible_price_bug(
        self, price: str, discount: str
    ) -> None:
        result = classify_offer(offer(price), RULES, reference=brl("400.00"))
        assert result.kind is OfferKind.POSSIBLE_PRICE_BUG
        assert result.reasons == (
            f"price {Decimal(price.replace(',', '.')):.2f} is {discount}% below the reference "
            "400.00 (threshold 60%)",
        )
        assert result.discount_percent == Decimal(discount)

    def test_price_above_the_reference_is_a_promotion_with_negative_discount(self) -> None:
        result = classify_offer(offer("500,00"), RULES, reference=brl("400.00"))
        assert result.kind is OfferKind.PROMOTION
        assert result.discount_percent == Decimal(-25)

    def test_without_a_reference_only_signals_count(self) -> None:
        result = classify_offer(offer("1,00"), RULES)
        assert result.kind is OfferKind.PROMOTION
        assert result.discount_percent is None

    @pytest.mark.parametrize(
        ("reference", "error", "message"),
        [
            (Money(Decimal("400"), "USD"), CurrencyMismatchError, "reference currency USD"),
            (brl("0"), ValueError, "greater than zero"),
            (Decimal("400"), TypeError, "reference must be Money"),
        ],
    )
    def test_invalid_reference(
        self, reference: object, error: type[Exception], message: str
    ) -> None:
        with pytest.raises(error, match=message):
            classify_offer(offer(), RULES, reference=reference)  # type: ignore[arg-type]


@pytest.mark.unit
class TestSignalTrigger:
    """Explicit pricing-error signals make a Possible Price Bug, whatever the discount."""

    @pytest.mark.parametrize(
        ("title", "extra_text", "signal"),
        [
            ("SSD Kingston NV2 1TB PROMOBUG", "", "promobug"),
            ("SSD Kingston NV2 1TB", "Corre que é bug!", "bug"),
            ("SSD Kingston NV2 1TB", "Possible PRICE ERROR on Amazon", "price error"),
            ("SSD Kingston NV2 1TB", "Parece erro de preço", "erro de preco"),
        ],
    )
    def test_signal_in_title_or_source_text(self, title: str, extra_text: str, signal: str) -> None:
        result = classify_offer(offer(title=title), RULES, extra_text=extra_text)
        assert result.kind is OfferKind.POSSIBLE_PRICE_BUG
        assert result.reasons == (f"pricing-error signal {signal!r}",)

    def test_signal_in_payment_terms_but_never_in_the_coupon(self) -> None:
        found = classify_offer(offer(payment_terms="price error, compre já"), RULES)
        assert found.is_possible_price_bug
        for coupon in ("BUG", "BUG10", "BUG-10", "PROMOBUG"):
            assert classify_offer(offer(coupon=coupon), RULES).kind is OfferKind.PROMOTION

    def test_a_phrase_never_spans_two_fields(self) -> None:
        result = classify_offer(
            offer(title="Livro O Erro de", payment_terms="preço à vista no Pix"), RULES
        )
        assert result.kind is OfferKind.PROMOTION

    @pytest.mark.parametrize("title", ["Blu-ray A Bug's Life", "Blu-ray A Bug\u2019s Life"])
    def test_possessives_are_not_the_signal(self, title: str) -> None:
        assert classify_offer(offer(title=title), RULES).kind is OfferKind.PROMOTION

    @pytest.mark.parametrize(
        "text", ["Debug cable", "Bugatti miniatura", "error 404 shirt", "Preço normal"]
    )
    def test_signal_needs_whole_words(self, text: str) -> None:
        assert classify_offer(offer(title=text), RULES).kind is OfferKind.PROMOTION

    def test_both_triggers_are_reported(self) -> None:
        result = classify_offer(offer("100,00"), RULES, reference=brl("400.00"), extra_text="bug")
        assert len(result.reasons) == 2
        assert result.reasons[1] == "pricing-error signal 'bug'"


@pytest.mark.unit
class TestBaselineIsolationAndWarning:
    """A Possible Price Bug never enters the baseline and always carries the warning."""

    def test_possible_price_bug_flags(self) -> None:
        result = classify_offer(offer(), RULES, extra_text="promobug")
        assert result.is_possible_price_bug
        assert result.exclude_from_baseline is True

    @pytest.mark.parametrize("kind", list(OfferKind))
    def test_flags_follow_the_kind_and_cannot_disagree(self, kind: OfferKind) -> None:
        result = OfferClassification(kind=kind)
        bug = kind is OfferKind.POSSIBLE_PRICE_BUG
        assert (result.exclude_from_baseline, result.is_possible_price_bug) == (bug, bug)


@pytest.mark.unit
class TestRulesValidation:
    """Rules refuse thresholds outside (0, 100) and empty signals."""

    @pytest.mark.parametrize(
        "percent", [Decimal(0), Decimal(100), Decimal("-5"), Decimal("NaN"), 60, 60.0]
    )
    def test_invalid_threshold(self, percent: object) -> None:
        with pytest.raises(ValueError, match="extreme_discount_percent"):
            PriceBugRules(percent, ("bug",))  # type: ignore[arg-type]

    @pytest.mark.parametrize("signals", ["bug", ("!!",), (7,), ()])
    def test_invalid_signals(self, signals: object) -> None:
        with pytest.raises(ValueError, match="signal"):
            PriceBugRules(Decimal(60), signals)  # type: ignore[arg-type]

    def test_generators_are_read_once(self) -> None:
        rules = PriceBugRules(Decimal(60), (s for s in ["bug"]))  # type: ignore[arg-type]
        assert rules.signals == ("bug",)
        assert rules.signal_in("é bug") == "bug"

    def test_wrong_argument_types(self) -> None:
        with pytest.raises(TypeError):
            classify_offer("offer", RULES)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            classify_offer(offer(), "rules")  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            classify_offer(offer(), RULES, extra_text=None)  # type: ignore[arg-type]


@pytest.mark.unit
class TestFromConfiguration:
    """classification.toml feeds the rules, with file-and-key errors."""

    def test_example_rules(self) -> None:
        rules = load_config(EXAMPLES).price_bug_rules()
        assert rules.extreme_discount_percent == Decimal(90)
        assert rules.signal_in("Preço errado no site!") == "preco errado"

    def test_example_rules_ninety_percent_boundary(self) -> None:
        rules = load_config(EXAMPLES).price_bug_rules()
        # 89.9% below 1000.00 (101.00) stays Promotion; 90.0% (100.00) is Possible Price Bug.
        below = classify_offer(offer("101,00"), rules, reference=brl("1000.00"))
        assert below.kind is OfferKind.PROMOTION
        at_limit = classify_offer(offer("100,00"), rules, reference=brl("1000.00"))
        assert at_limit.kind is OfferKind.POSSIBLE_PRICE_BUG
        assert at_limit.reasons == (
            "price 100.00 is 90.0% below the reference 1000.00 (threshold 90%)",
        )

    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ('[price_bug]\nextreme_discount_percent = "100"\nsignals = ["bug"]\n', "less than 100"),
            ('[price_bug]\nextreme_discount_percent = 60.0\nsignals = ["bug"]\n', "as strings"),
            ('[price_bug]\nextreme_discount_percent = "60"\nsignals = []\n', "at least 1 item"),
            (
                '[price_bug]\nextreme_discount_percent = "60"\nsignals = ["--"]\n',
                "letters or digits",
            ),
            ("", "price_bug: Field required"),
        ],
    )
    def test_invalid_classification_file(self, tmp_path: Path, text: str, message: str) -> None:
        target = tmp_path / "config"
        shutil.copytree(EXAMPLES, target)
        (target / "classification.toml").write_text(text, encoding="utf-8")
        with pytest.raises(ConfigError, match=r"^classification\.toml: ") as caught:
            load_config(target)
        assert message in str(caught.value)


@pytest.mark.unit
class TestStoreMaxPriceTrigger:
    """Optional per-store price ceiling flags Possible Price Bugs without history."""

    def test_at_or_below_store_ceiling_is_a_possible_price_bug(self) -> None:
        rules = PriceBugRules(
            Decimal(60),
            ("bug",),
            store_max_price={"terabyte": Decimal("5.00"), "pichau": Decimal("5.00")},
        )
        for store, price in (("terabyte", "1,40"), ("terabyte", "5,00"), ("pichau", "4,00")):
            result = classify_offer(offer(price, store=store), rules)
            assert result.kind is OfferKind.POSSIBLE_PRICE_BUG
            assert result.exclude_from_baseline is True
            assert result.discount_percent is None
            assert result.reasons == (
                f"price {Decimal(price.replace(',', '.')):.2f} is at or below the {store} "
                "ceiling 5.00",
            )

    def test_above_store_ceiling_is_a_promotion(self) -> None:
        rules = PriceBugRules(Decimal(60), ("bug",), store_max_price={"terabyte": Decimal("5.00")})
        result = classify_offer(offer("5,01", store="terabyte"), rules)
        assert result.kind is OfferKind.PROMOTION
        assert result.reasons == ()

    def test_other_stores_and_missing_store_are_unaffected(self) -> None:
        rules = PriceBugRules(Decimal(60), ("bug",), store_max_price={"terabyte": Decimal("5.00")})
        assert classify_offer(offer("1,00", store="amazon"), rules).kind is OfferKind.PROMOTION
        assert classify_offer(offer("1,00"), rules).kind is OfferKind.PROMOTION

    def test_without_store_max_price_behavior_is_unchanged(self) -> None:
        result = classify_offer(offer("1,00", store="terabyte"), RULES)
        assert result.kind is OfferKind.PROMOTION
        assert rules_empty_check(RULES)

    def test_store_matching_uses_canonical_lowercase_id(self) -> None:
        rules = PriceBugRules(Decimal(60), ("bug",), store_max_price={"terabyte": Decimal("5.00")})
        result = classify_offer(offer("1,95", store="Terabyte"), rules)
        assert result.kind is OfferKind.POSSIBLE_PRICE_BUG

    def test_store_ceiling_combines_with_signal_and_discount_reasons(self) -> None:
        rules = PriceBugRules(Decimal(60), ("bug",), store_max_price={"terabyte": Decimal("5.00")})
        result = classify_offer(
            offer("1,95", store="terabyte"),
            rules,
            reference=brl("400.00"),
            extra_text="bug",
        )
        assert result.kind is OfferKind.POSSIBLE_PRICE_BUG
        assert len(result.reasons) == 3
        assert result.reasons[2] == "price 1.95 is at or below the terabyte ceiling 5.00"

    @pytest.mark.parametrize(
        "bad",
        [
            "terabyte",
            {"": Decimal("5.00")},
            {"Terabyte": Decimal("5.00")},
            {"tera byte": Decimal("5.00")},
            {"terabyte": Decimal("0")},
            {"terabyte": Decimal("-1")},
            {"terabyte": Decimal("NaN")},
            {"terabyte": 5},
            {"terabyte": 5.0},
            {"terabyte": True},
        ],
    )
    def test_invalid_store_max_price_is_rejected(self, bad: object) -> None:
        with pytest.raises((TypeError, ValueError)):
            PriceBugRules(Decimal(60), ("bug",), store_max_price=bad)  # type: ignore[arg-type]

    def test_store_max_price_is_immutable_copy(self) -> None:
        source = {"terabyte": Decimal("5.00")}
        rules = PriceBugRules(Decimal(60), ("bug",), store_max_price=source)
        source["pichau"] = Decimal("5.00")
        assert "pichau" not in rules.store_max_price
        with pytest.raises(TypeError):
            rules.store_max_price["amazon"] = Decimal("1.00")  # type: ignore[index]

    def test_price_bug_rules_remain_hashable(self) -> None:
        assert isinstance(hash(RULES), int)
        with_ceilings = PriceBugRules(
            Decimal(60), ("bug",), store_max_price={"terabyte": Decimal("5.00")}
        )
        assert isinstance(hash(with_ceilings), int)
        assert RULES in {RULES}

    def test_from_classification_toml_with_optional_store_max_price(self, tmp_path: Path) -> None:
        target = tmp_path / "config"
        shutil.copytree(EXAMPLES, target)
        (target / "classification.toml").write_text(
            "[price_bug]\n"
            'extreme_discount_percent = "60"\n'
            'signals = ["bug"]\n'
            'store_max_price = { terabyte = "5.00", pichau = "5.00" }\n',
            encoding="utf-8",
        )
        rules = load_config(target).price_bug_rules()
        assert rules.store_max_price == {
            "terabyte": Decimal("5.00"),
            "pichau": Decimal("5.00"),
        }

    @pytest.mark.parametrize(
        ("line", "message"),
        [
            ("store_max_price = { terabyte = 5.0 }\n", "as strings"),
            ('store_max_price = { terabyte = "0" }\n', "greater than 0"),
            ('store_max_price = { "Tera Byte" = "5.00" }\n', "pattern"),
        ],
    )
    def test_invalid_store_max_price_in_toml(self, tmp_path: Path, line: str, message: str) -> None:
        target = tmp_path / "config"
        shutil.copytree(EXAMPLES, target)
        (target / "classification.toml").write_text(
            '[price_bug]\nextreme_discount_percent = "60"\nsignals = ["bug"]\n' + line,
            encoding="utf-8",
        )
        with pytest.raises(ConfigError, match=r"^classification\.toml: ") as caught:
            load_config(target)
        assert message in str(caught.value)


def rules_empty_check(rules: PriceBugRules) -> bool:
    return dict(rules.store_max_price) == {}


@pytest.mark.unit
@pytest.mark.parametrize("percent", [Decimal("0.5"), Decimal("99.9")])
def test_thresholds_just_inside_the_limits_are_valid(percent: Decimal) -> None:
    assert PriceBugRules(percent, ("bug",)).extreme_discount_percent == percent


@pytest.mark.unit
def test_tiny_positive_price_never_shows_one_hundred_percent() -> None:
    result = classify_offer(offer("0,40"), RULES, reference=brl("1000.00"))
    assert result.reasons[0].startswith("price 0.40 is 99.9% below")


@pytest.mark.unit
def test_threshold_comparison_does_not_depend_on_decimal_precision() -> None:
    import decimal

    rules = PriceBugRules(Decimal("66.67"), ("bug",))
    with decimal.localcontext(prec=4):
        result = classify_offer(offer("100,00"), rules, reference=brl("300.00"))
    assert result.kind is OfferKind.PROMOTION  # 66.666...% is below 66.67%
