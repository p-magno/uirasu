"""Unit tests for Promotion vs. Possible Price Bug classification (issue #22, ADR 0005)."""

from __future__ import annotations

import copy
import shutil
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.config import ConfigError, load_config
from uirasu.domain.classification import (
    OfferClassification,
    OfferKind,
    PriceBugRules,
    PriceHistoryRules,
    classify_offer,
)
from uirasu.domain.money import MARKET_BR, CurrencyMismatchError, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.ports.price_history import PriceObservation

EXAMPLES = Path(__file__).resolve().parents[2] / "config" / "examples"
RULES = PriceBugRules(Decimal(60), ("bug", "promobug", "price error", "erro de preco"))
T0 = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def offer(price: str = "400,00", title: str = "SSD Kingston NV2 1TB", **extra: object) -> Offer:
    return OfferNormalizer(MARKET_BR).normalize(
        RawOffer(title=title, price=price, source="example", observed_at=T0, **extra)  # type: ignore[arg-type]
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

    @pytest.mark.parametrize("kind", list(OfferKind))
    def test_a_price_mark_sets_both_flags_and_never_the_kind(self, kind: OfferKind) -> None:
        result = OfferClassification(kind=kind, marked_by_price=True)
        assert result.kind is kind
        assert (result.exclude_from_baseline, result.is_possible_price_bug) == (True, True)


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


TYPES = (
    "gabinete",
    "water cooler",
    "fonte",
    "monitor",
    "placa mãe",
    "placa de vídeo",
    "ssd",
    "notebook",
    "kit fan",
    "kit ventoinhas",
)


KABUM = "https://www.kabum.com.br/produto/100001"
AMAZON = "https://www.amazon.com.br/dp/B0EXAMPLE1"


def ceiling_rules(**ceilings: str) -> PriceBugRules:
    return PriceBugRules(
        Decimal(60),
        ("bug",),
        store_max_price=tuple((store, Decimal(price)) for store, price in ceilings.items()),
        expensive_product_types=TYPES,
    )


@pytest.mark.unit
class TestStoreCeilingTrigger:
    """An expensive kind of product at a store's ceiling gets the price mark (ADR 0117)."""

    def test_below_the_store_ceiling_is_a_possible_price_bug(self) -> None:
        rules = ceiling_rules(kabum="5.00", amazon="5.00")
        for store, url, price in (("kabum", KABUM, "1,40"), ("amazon", AMAZON, "4,00")):
            result = classify_offer(offer(price, url=url), rules)
            assert result.kind is OfferKind.PROMOTION
            assert result.marked_by_price is True
            assert result.is_possible_price_bug is True
            assert result.exclude_from_baseline is True
            assert result.discount_percent is None
            assert result.reasons == (
                f"price {Decimal(price.replace(',', '.')):.2f} is at or below the {store} "
                "ceiling 5.00 for 'ssd'",
            )

    def test_the_ceiling_itself_is_flagged(self) -> None:
        rules = ceiling_rules(kabum="5.00")
        assert classify_offer(offer("5,00", url=KABUM), rules).is_possible_price_bug

    def test_above_store_ceiling_is_a_promotion(self) -> None:
        result = classify_offer(offer("5,01", url=KABUM), ceiling_rules(kabum="5.00"))
        assert not result.is_possible_price_bug
        assert result.reasons == ()

    def test_other_stores_and_missing_store_are_unaffected(self) -> None:
        rules = ceiling_rules(kabum="5.00")
        assert not classify_offer(offer("1,00", url=AMAZON), rules).is_possible_price_bug
        assert not classify_offer(offer("1,00"), rules).is_possible_price_bug

    def test_each_store_has_its_own_ceiling(self) -> None:
        rules = ceiling_rules(kabum="5.00", amazon="9.00")
        assert not classify_offer(offer("8,00", url=KABUM), rules).is_possible_price_bug
        assert classify_offer(offer("8,00", url=AMAZON), rules).is_possible_price_bug

    @pytest.mark.parametrize("named", ["amazon", "KaBuM", "store_a"])
    def test_the_store_is_the_one_of_the_link_not_the_one_the_source_names(
        self, named: str
    ) -> None:
        sold = offer("1,95", url=KABUM, store=named)
        assert sold.store == named
        result = classify_offer(sold, ceiling_rules(kabum="5.00"))
        assert result.reasons == ("price 1.95 is at or below the kabum ceiling 5.00 for 'ssd'",)
        others = classify_offer(sold, ceiling_rules(amazon="5.00", store_a="5.00"))
        assert not others.is_possible_price_bug

    @pytest.mark.parametrize("url", [None, "https://example.org/p/123"])
    def test_without_a_recognized_retailer_in_the_link_the_ceiling_is_off(
        self, url: str | None
    ) -> None:
        link = {} if url is None else {"url": url}
        result = classify_offer(offer("1,95", store="kabum", **link), ceiling_rules(kabum="5.00"))
        assert not result.is_possible_price_bug

    @pytest.mark.parametrize(
        ("title", "product_type"),
        [
            ("Gabinete Gamer Aquário Mini Tower", "gabinete"),
            ("GABINETE GAMER", "gabinete"),
            ("🔥 Gabinete Gamer", "gabinete"),
            ("Water Cooler 360mm, Branco", "water cooler"),
            ("Water-Cooler 360mm", "water cooler"),
            ("Placa-Mãe B860, DDR5", "placa mãe"),
            ("PLACA MAE B860", "placa mãe"),
            ("Placa de Video 8GB", "placa de vídeo"),
            ("Fonte 1200W, 80 Plus Gold", "fonte"),
            ("Kit Fan com 3 Unidades", "kit fan"),
            ("Kit Ventoinhas ARGB, 5x120mm + Controladora", "kit ventoinhas"),
        ],
    )
    def test_the_name_starts_with_an_expensive_type(self, title: str, product_type: str) -> None:
        result = classify_offer(offer("4,00", title, url=KABUM), ceiling_rules(kabum="5.00"))
        assert result.is_possible_price_bug
        assert result.reasons == (
            f"price 4.00 is at or below the kabum ceiling 5.00 for {product_type!r}",
        )

    @pytest.mark.parametrize(
        "title",
        [
            "Suporte de Placa de Vídeo",
            "Cooler para Gabinete 120mm",
            "Base para Notebook",
            "Cabo para Monitor",
            "Adaptador para Fonte",
            "Ventoinha 120mm",
            "Fan 120mm para Gabinete",
            "Kit Teclado e Mouse",
            "Kit com 20 Pontas para Caneta",
            "Mousepad Gamer",
            "Mouse para Notebook",
            "Pasta Térmica",
            "Fontes Tipográficas, Livro",
            "Monitoramento Residencial",
            "Placa de Rede",
            "Kit",
        ],
    )
    def test_a_name_that_does_not_start_with_a_type_is_out_of_the_ceiling(self, title: str) -> None:
        result = classify_offer(offer("4,00", title, url=KABUM), ceiling_rules(kabum="5.00"))
        assert not result.is_possible_price_bug
        assert result.reasons == ()

    @pytest.mark.parametrize("title", ["Monitor suporte", "SSD case", "Notebook sleeve"])
    def test_known_limit_an_accessory_named_after_the_type_is_flagged(self, title: str) -> None:
        # Only the start of the name is read (ADR 0117): there is no list of excluded words.
        rules = ceiling_rules(kabum="5.00")
        assert classify_offer(offer("5,00", title, url=KABUM), rules).is_possible_price_bug
        assert not classify_offer(offer("5,01", title, url=KABUM), rules).is_possible_price_bug

    def test_an_accessory_keeps_the_other_triggers(self) -> None:
        rules = ceiling_rules(kabum="5.00")
        by_signal = classify_offer(offer("4,00", "BUG Mousepad", url=KABUM), rules)
        assert by_signal.reasons == ("pricing-error signal 'bug'",)
        by_discount = classify_offer(
            offer("4,00", "Mousepad", url=KABUM), rules, reference=brl("40.00")
        )
        assert by_discount.is_possible_price_bug

    def test_store_ceiling_combines_with_signal_and_discount_reasons(self) -> None:
        result = classify_offer(
            offer("1,95", url=KABUM),
            ceiling_rules(kabum="5.00"),
            reference=brl("400.00"),
            extra_text="bug",
        )
        assert result.kind is OfferKind.POSSIBLE_PRICE_BUG  # the signal and the reference say so
        assert result.marked_by_price is True
        assert len(result.reasons) == 3
        assert result.reasons[2] == "price 1.95 is at or below the kabum ceiling 5.00 for 'ssd'"

    def test_without_the_optional_keys_nothing_changes(self) -> None:
        result = classify_offer(offer("1,00", url=KABUM), RULES)
        assert result == OfferClassification(OfferKind.PROMOTION)
        assert RULES.store_max_price == ()
        assert RULES.expensive_product_types == ()

    def test_a_ceiling_without_product_types_is_rejected(self) -> None:
        # Alone it would either warn about a mouse pad that really costs this or do nothing.
        with pytest.raises(ValueError, match="expensive_product_types"):
            PriceBugRules(Decimal(60), ("bug",), store_max_price=(("kabum", Decimal("5.00")),))

    def test_product_types_without_a_ceiling_do_nothing(self) -> None:
        # Removing the ceiling is the way to turn the trigger off.
        rules = PriceBugRules(Decimal(60), ("bug",), expensive_product_types=TYPES)
        assert not classify_offer(offer("0,01", url=KABUM), rules).is_possible_price_bug

    @pytest.mark.parametrize(
        "bad",
        [
            "kabum",
            ("kabum",),
            5,
            (("", Decimal("5.00")),),
            (("Kabum", Decimal("5.00")),),
            (("ka bum", Decimal("5.00")),),
            ((5, Decimal("5.00")),),
            (("kabum", Decimal("0")),),
            (("kabum", Decimal("-1")),),
            (("kabum", Decimal("NaN")),),
            (("kabum", 5),),
            (("kabum", 5.0),),
            (("kabum", True),),
        ],
    )
    def test_invalid_store_max_price_is_rejected(self, bad: object) -> None:
        with pytest.raises((TypeError, ValueError), match="store_max_price"):
            PriceBugRules(
                Decimal(60),
                ("bug",),
                store_max_price=bad,  # type: ignore[arg-type]
                expensive_product_types=TYPES,
            )

    @pytest.mark.parametrize("bad", ["ssd", ("ssd", ""), ("ssd", " - "), ("ssd", 5)])
    def test_invalid_product_types_are_rejected(self, bad: object) -> None:
        with pytest.raises(ValueError, match="expensive_product_types"):
            PriceBugRules(Decimal(60), ("bug",), expensive_product_types=bad)  # type: ignore[arg-type]

    def test_the_optional_keys_are_immutable_copies(self) -> None:
        ceilings, types = [("kabum", Decimal("5.00"))], ["ssd"]
        rules = PriceBugRules(
            Decimal(60),
            ("bug",),
            store_max_price=ceilings,  # type: ignore[arg-type]
            expensive_product_types=types,  # type: ignore[arg-type]
        )
        ceilings.append(("amazon", Decimal("5.00")))
        types.append("mouse")
        assert rules.store_max_price == (("kabum", Decimal("5.00")),)
        assert rules.expensive_product_types == ("ssd",)
        with pytest.raises(FrozenInstanceError):
            rules.store_max_price = ()  # type: ignore[misc]

    def test_equal_rules_are_equal_and_hash_alike(self) -> None:
        rules = ceiling_rules(kabum="5.00", amazon="9.00")
        same = ceiling_rules(amazon="9.00", kabum="5.00")
        assert rules == same
        assert hash(rules) == hash(same)
        assert len({RULES, rules, same, ceiling_rules(kabum="5.00")}) == 3

    @pytest.mark.parametrize("rules", [RULES, ceiling_rules(kabum="5.00", amazon="9.00")])
    def test_the_rules_convert_and_copy_like_any_dataclass(self, rules: PriceBugRules) -> None:
        converted = asdict(rules)
        assert converted["store_max_price"] == rules.store_max_price
        assert converted["history"] is None
        assert replace(rules) == rules
        assert copy.deepcopy(rules) == rules

    @staticmethod
    def _load(tmp_path: Path, lines: str) -> PriceBugRules:
        target = tmp_path / "config"
        shutil.copytree(EXAMPLES, target)
        (target / "classification.toml").write_text(
            '[price_bug]\nextreme_discount_percent = "60"\nsignals = ["bug"]\n' + lines,
            encoding="utf-8",
        )
        return load_config(target).price_bug_rules()

    def test_from_classification_toml(self, tmp_path: Path) -> None:
        rules = self._load(
            tmp_path,
            'store_max_price = { kabum = "5.00", amazon = "7.50" }\n'
            'expensive_product_types = ["placa de vídeo", "kit fan"]\n',
        )
        assert rules.store_max_price == (("amazon", Decimal("7.50")), ("kabum", Decimal("5.00")))
        assert rules.expensive_product_types == ("placa de vídeo", "kit fan")
        assert classify_offer(
            offer("5,00", "Placa de Video 8GB", url=KABUM), rules
        ).is_possible_price_bug

    @pytest.mark.parametrize(
        ("lines", "message"),
        [
            ("store_max_price = { kabum = 5.0 }\n", "as strings"),
            ('store_max_price = { kabum = "0" }\n', "greater than 0"),
            ('store_max_price = { "Store A" = "5.00" }\n', "pattern"),
            ('store_max_price = { kabum = "5.00" }\n', "needs expensive_product_types"),
            (
                'store_max_price = { kabum = "5.00" }\nexpensive_product_types = []\n',
                "needs expensive_product_types",
            ),
            ('expensive_product_types = ["---"]\n', "needs letters or digits"),
        ],
    )
    def test_invalid_optional_keys_in_toml(self, tmp_path: Path, lines: str, message: str) -> None:
        with pytest.raises(ConfigError, match=r"^classification\.toml: ") as caught:
            self._load(tmp_path, lines)
        assert message in str(caught.value)

    def test_the_commented_example_is_valid(self, tmp_path: Path) -> None:
        """The optional lines of the public example work when someone uncomments them."""
        text = (EXAMPLES / "classification.toml").read_text(encoding="utf-8")
        block = text.split("# store_max_price", 1)[1].split("\n\n", 1)[0]
        lines = "# store_max_price" + block
        rules = self._load(tmp_path, "\n".join(x[2:] for x in lines.splitlines()) + "\n")
        assert rules.store_max_price
        assert rules.expensive_product_types


HISTORY = PriceHistoryRules(min_samples=3, lookback_days=60, max_spread=Decimal("1.5"))
USUAL = PriceBugRules(Decimal(90), ("bug",), history=HISTORY)
DAY = timedelta(days=1)


def comparable(price: str = "30,00", **extra: object) -> Offer:
    return offer(price, **{"url": KABUM, "price_comparable": True, **extra})


def seen(
    amount: str, ago: timedelta = DAY, *, of: Offer | None = None, bug: bool = False
) -> PriceObservation:
    key = (comparable() if of is None else of).product_key
    return PriceObservation(key, brl(amount), T0 - ago, "other", bug)


STEADY = (seen("290.00", 3 * DAY), seen("300.00", 2 * DAY), seen("310.00"))  # median 300.00


@pytest.mark.unit
class TestUsualPriceTrigger:
    """A price at least 90% below the usual price of the same product gets the mark (ADR 0118)."""

    @pytest.mark.parametrize(("price", "marked"), [("30,00", True), ("30,01", False)])
    def test_ninety_percent_below_the_median_is_marked(self, price: str, marked: bool) -> None:
        result = classify_offer(comparable(price), USUAL, history=STEADY)
        assert result.kind is OfferKind.PROMOTION
        assert result.marked_by_price is marked
        assert result.is_possible_price_bug is marked
        assert result.exclude_from_baseline is marked
        assert result.discount_percent is None
        assert result.reasons == (
            (
                "price 30.00 is 90.0% below the usual price 300.00 of 3 earlier prices "
                "(threshold 90%)",
            )
            if marked
            else ()
        )

    def test_the_cut_is_the_configured_extreme_discount(self) -> None:
        rules = PriceBugRules(Decimal(50), ("bug",), history=HISTORY)
        assert classify_offer(comparable("150,00"), rules, history=STEADY).marked_by_price
        assert not classify_offer(comparable("150,01"), rules, history=STEADY).marked_by_price

    def test_an_offer_the_source_did_not_mark_as_comparable_is_never_compared(self) -> None:
        plain = comparable(price_comparable=False)
        assert classify_offer(plain, USUAL, history=STEADY).reasons == ()

    def test_without_the_section_the_trigger_does_not_exist(self) -> None:
        rules = PriceBugRules(Decimal(90), ("bug",))
        assert rules.history is None
        assert rules.lookback_for(comparable()) is None
        assert classify_offer(comparable(), rules, history=STEADY).reasons == ()

    def test_only_a_native_key_is_compared(self) -> None:
        by_title = comparable(url=None)
        assert str(by_title.product_key).startswith("title:")
        history = tuple(seen(p, of=by_title) for p in ("290.00", "300.00", "310.00"))
        assert classify_offer(by_title, USUAL, history=history).reasons == ()
        assert USUAL.lookback_for(by_title) is None
        assert USUAL.lookback_for(comparable()) == 60 * DAY

    def test_the_same_code_at_another_store_is_another_product(self) -> None:
        assert str(comparable().product_key) == "native:kabum:100001"
        other = ProductKey(ProductKeyKind.NATIVE, "store_a:100001")
        history = tuple(replace(o, product_key=other) for o in STEADY)
        assert classify_offer(comparable(), USUAL, history=history).reasons == ()

    def test_fewer_prices_than_configured_abstain(self) -> None:
        assert classify_offer(comparable(), USUAL, history=STEADY[1:]).reasons == ()
        assert classify_offer(comparable(), USUAL).reasons == ()

    @pytest.mark.parametrize(
        ("ago", "marked"),
        [
            (60 * DAY, True),  # the first instant of the window
            (60 * DAY + timedelta(microseconds=1), False),
            (timedelta(microseconds=1), True),
            (timedelta(0), False),  # strictly earlier: the offer's own price never counts
            (-DAY, False),
        ],
    )
    def test_only_earlier_prices_inside_the_window_count(
        self, ago: timedelta, marked: bool
    ) -> None:
        history = (*STEADY[1:], seen("290.00", ago))
        assert classify_offer(comparable(), USUAL, history=history).marked_by_price is marked

    def test_a_flagged_price_is_not_a_usual_price(self) -> None:
        history = (*STEADY[1:], seen("290.00", 3 * DAY, bug=True))
        assert classify_offer(comparable(), USUAL, history=history).reasons == ()

    @pytest.mark.parametrize(("highest", "marked"), [("450.00", True), ("450.01", False)])
    def test_an_unstable_history_abstains(self, highest: str, marked: bool) -> None:
        history = (seen("300.00", 3 * DAY), seen("300.00", 2 * DAY), seen(highest))
        assert classify_offer(comparable(), USUAL, history=history).marked_by_price is marked

    def test_the_ceiling_and_the_usual_price_give_one_mark(self) -> None:
        rules = PriceBugRules(
            Decimal(90),
            ("bug",),
            store_max_price=(("kabum", Decimal("5.00")),),
            expensive_product_types=("ssd",),
            history=HISTORY,
        )
        result = classify_offer(comparable("5,00"), rules, history=STEADY)
        assert result.kind is OfferKind.PROMOTION
        assert result.marked_by_price is True
        assert len(result.reasons) == 2

    def test_a_signal_still_decides_the_kind(self) -> None:
        result = classify_offer(comparable(title="BUG SSD NV2"), USUAL, history=STEADY)
        assert result.kind is OfferKind.POSSIBLE_PRICE_BUG
        assert len(result.reasons) == 2

    @pytest.mark.parametrize(
        "bad",
        [
            {"min_samples": 0},
            {"min_samples": True},
            {"min_samples": Decimal(3)},
            {"lookback_days": 0},
            {"lookback_days": 1.5},
            {"max_spread": Decimal("0.99")},
            {"max_spread": Decimal("NaN")},
            {"max_spread": 1.5},
        ],
    )
    def test_invalid_history_rules_are_rejected(self, bad: dict[str, object]) -> None:
        values = {"min_samples": 3, "lookback_days": 60, "max_spread": Decimal("1.5"), **bad}
        with pytest.raises(ValueError, match=next(iter(bad))):
            PriceHistoryRules(**values)  # type: ignore[arg-type]

    def test_the_history_rules_must_be_the_domain_type(self) -> None:
        with pytest.raises(TypeError, match="history"):
            PriceBugRules(Decimal(90), ("bug",), history={"min_samples": 3})  # type: ignore[arg-type]

    @staticmethod
    def _load(tmp_path: Path, section: str) -> PriceBugRules:
        target = tmp_path / "config"
        shutil.copytree(EXAMPLES, target)
        (target / "classification.toml").write_text(
            '[price_bug]\nextreme_discount_percent = "90"\nsignals = ["bug"]\n' + section,
            encoding="utf-8",
        )
        return load_config(target).price_bug_rules()

    def test_from_classification_toml(self, tmp_path: Path) -> None:
        section = '[price_bug.history]\nmin_samples = 3\nlookback_days = 60\nmax_spread = "1.5"\n'
        assert self._load(tmp_path, section) == USUAL
        assert hash(USUAL) == hash(replace(USUAL))

    @pytest.mark.parametrize(
        ("lines", "message"),
        [
            ('min_samples = 0\nlookback_days = 60\nmax_spread = "1.5"\n', "greater than or equal"),
            ('min_samples = 3\nlookback_days = 0\nmax_spread = "1.5"\n', "greater than or equal"),
            ("min_samples = 3\nlookback_days = 60\nmax_spread = 1.5\n", "as strings"),
            ('min_samples = 3\nlookback_days = 60\nmax_spread = "0.9"\n', "greater than or equal"),
            ("min_samples = 3\nlookback_days = 60\n", "max_spread: Field required"),
        ],
    )
    def test_an_invalid_section_is_refused(self, tmp_path: Path, lines: str, message: str) -> None:
        with pytest.raises(ConfigError, match=r"^classification\.toml: ") as caught:
            self._load(tmp_path, "[price_bug.history]\n" + lines)
        assert message in str(caught.value)

    def test_the_commented_example_is_valid(self, tmp_path: Path) -> None:
        text = (EXAMPLES / "classification.toml").read_text(encoding="utf-8")
        block = "# [price_bug.history]" + text.split("# [price_bug.history]", 1)[1]
        lines = block.split("\n\n", 1)[0].splitlines()
        assert self._load(tmp_path, "\n".join(x[2:] for x in lines) + "\n").history is not None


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


@pytest.mark.unit
@pytest.mark.parametrize(
    ("price", "steep"),
    [
        ("10.00", True),
        ("10.000000000000000000000000001", False),  # one more digit than Decimal keeps
        ("10.01", False),
        ("9.999999999999999999999999999", True),
    ],
)
def test_the_threshold_is_compared_before_any_rounding(price: str, steep: bool) -> None:
    exact = replace(comparable(), price=brl(price))
    by_reference = classify_offer(exact, USUAL, reference=brl("100.00"))
    assert (by_reference.kind is OfferKind.POSSIBLE_PRICE_BUG) is steep
    usual = classify_offer(exact, USUAL, history=[seen("100.00", n * DAY) for n in (1, 2, 3)])
    assert usual.marked_by_price is steep
