"""Unit tests for Money, Market, and locale-aware price parsing/formatting."""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal

import pytest

from uirasu.domain import (
    DEFAULT_MARKETS,
    ISO_4217_MINOR_UNITS,
    MARKET_BR,
    MARKET_DE,
    MARKET_ES,
    MARKET_EU,
    MARKET_GB,
    MARKET_PT,
    MARKET_US,
    SUPPORTED_LOCALES,
    CurrencyMismatchError,
    InvalidCurrencyError,
    InvalidMarketError,
    Market,
    Money,
    MoneyError,
    PriceParseError,
    currency_symbol,
    format_price,
    parse_price,
)


@pytest.mark.unit
class TestMoneyConstruction:
    """Validation and immutability invariants on Money."""

    def test_creates_money_with_decimal_and_iso_currency(self) -> None:
        price = Money(Decimal("1299.90"), "BRL")
        assert price.amount == Decimal("1299.90")
        assert price.currency == "BRL"
        assert price.minor_units == 2
        assert price.is_positive
        assert not price.is_zero
        assert not price.is_negative

    def test_money_is_immutable(self) -> None:
        price = Money(Decimal("49.99"), "EUR")
        with pytest.raises(AttributeError):
            price.amount = Decimal("10.00")  # type: ignore[misc]

    @pytest.mark.parametrize("bad_amount", [10.99, 10, "10.99", True, None])
    def test_rejects_non_decimal_amount(self, bad_amount: object) -> None:
        with pytest.raises(TypeError, match="Decimal"):
            Money(bad_amount, "BRL")  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "non_finite",
        [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")],
    )
    def test_rejects_non_finite_decimal(self, non_finite: Decimal) -> None:
        with pytest.raises(ValueError, match="finite"):
            Money(non_finite, "USD")

    @pytest.mark.parametrize(
        "bad_currency",
        ["", "BR", "BRLX", "brl", "R$", "123", "ZZZ", "FOO", "BRL ", " BRL"],
    )
    def test_rejects_invalid_iso_4217_currency(self, bad_currency: str) -> None:
        with pytest.raises(InvalidCurrencyError):
            Money(Decimal("10.00"), bad_currency)

    def test_rejects_non_string_currency(self) -> None:
        with pytest.raises(InvalidCurrencyError):
            Money(Decimal("10.00"), 986)  # type: ignore[arg-type]

    def test_normalizes_negative_zero_to_positive_zero(self) -> None:
        zero = Money(Decimal("-0.00"), "BRL")
        assert not zero.amount.is_signed()
        assert zero == Money(Decimal("0.00"), "BRL")
        assert zero.is_zero
        assert not zero.is_positive
        assert not zero.is_negative

    def test_allows_signed_negative_money_for_margin_losses(self) -> None:
        loss = Money(Decimal("-25.50"), "BRL")
        assert loss.is_negative
        assert not loss.is_positive
        assert not loss.is_zero
        assert abs(loss) == Money(Decimal("25.50"), "BRL")

    def test_zero_factory_uses_currency_minor_units(self) -> None:
        assert Money.zero("BRL") == Money(Decimal("0.00"), "BRL")
        assert str(Money.zero("BRL").amount) == "0.00"
        assert str(Money.zero("JPY").amount) == "0"
        assert str(Money.zero("KWD").amount) == "0.000"

    def test_equality_and_hashing_across_equivalent_decimal_scales(self) -> None:
        a = Money(Decimal("10.0"), "USD")
        b = Money(Decimal("10.00"), "USD")
        c = Money(Decimal("10.00"), "EUR")
        assert a == b
        assert hash(a) == hash(b)
        assert a != c
        assert len({a, b, c}) == 2

    def test_quantized_respects_currency_minor_units(self) -> None:
        brl = Money(Decimal("10.125"), "BRL")
        assert brl.quantized() == Money(Decimal("10.13"), "BRL")
        assert brl.quantized(rounding=ROUND_HALF_EVEN) == Money(Decimal("10.12"), "BRL")

        jpy = Money(Decimal("1500.6"), "JPY")
        assert jpy.quantized() == Money(Decimal("1501"), "JPY")

        kwd = Money(Decimal("1.2345"), "KWD")
        assert kwd.quantized() == Money(Decimal("1.235"), "KWD")

    def test_str_representation_is_unambiguous(self) -> None:
        assert str(Money(Decimal("1299.90"), "BRL")) == "BRL 1299.90"
        assert "BRL" in ISO_4217_MINOR_UNITS
        assert "EUR" in ISO_4217_MINOR_UNITS
        assert "USD" in ISO_4217_MINOR_UNITS
        assert "GBP" in ISO_4217_MINOR_UNITS


@pytest.mark.unit
class TestMoneyArithmeticAndComparison:
    """Currency-safe arithmetic and comparison operations."""

    def test_same_currency_addition_and_subtraction(self) -> None:
        a = Money(Decimal("100.50"), "BRL")
        b = Money(Decimal("49.25"), "BRL")
        assert a + b == Money(Decimal("149.75"), "BRL")
        assert a - b == Money(Decimal("51.25"), "BRL")
        assert b - a == Money(Decimal("-51.25"), "BRL")

    def test_unary_operators(self) -> None:
        m = Money(Decimal("42.00"), "EUR")
        assert -m == Money(Decimal("-42.00"), "EUR")
        assert +m == m
        assert abs(-m) == m

    def test_cross_currency_addition_and_subtraction_raise(self) -> None:
        brl = Money(Decimal("100.00"), "BRL")
        usd = Money(Decimal("100.00"), "USD")
        with pytest.raises(CurrencyMismatchError, match=r"BRL.*USD"):
            _ = brl + usd
        with pytest.raises(CurrencyMismatchError, match=r"BRL.*USD"):
            _ = brl - usd

    def test_addition_and_subtraction_with_non_money_raise_type_error(self) -> None:
        brl = Money(Decimal("10.00"), "BRL")
        with pytest.raises(TypeError):
            _ = brl + Decimal("5.00")  # type: ignore[operator]
        with pytest.raises(TypeError):
            _ = brl - Decimal("5.00")  # type: ignore[operator]

    def test_scalar_multiplication_with_decimal_and_int(self) -> None:
        price = Money(Decimal("100.00"), "USD")
        assert price * Decimal("0.85") == Money(Decimal("85.00"), "USD")
        assert Decimal("0.85") * price == Money(Decimal("85.00"), "USD")
        assert price * 3 == Money(Decimal("300.00"), "USD")
        assert 3 * price == Money(Decimal("300.00"), "USD")

    @pytest.mark.parametrize("bad_factor", [1.5, True, False, "2"])
    def test_scalar_multiplication_rejects_float_bool_and_str(self, bad_factor: object) -> None:
        price = Money(Decimal("100.00"), "USD")
        with pytest.raises(TypeError):
            _ = price * bad_factor  # type: ignore[operator]
        with pytest.raises(TypeError):
            _ = bad_factor * price  # type: ignore[operator]

    def test_scalar_multiplication_rejects_non_finite_decimal(self) -> None:
        price = Money(Decimal("100.00"), "USD")
        with pytest.raises(ValueError, match="finite"):
            _ = price * Decimal("NaN")
        with pytest.raises(ValueError, match="finite"):
            _ = Decimal("Infinity") * price

    def test_division_by_scalar_and_same_currency_money(self) -> None:
        price = Money(Decimal("300.00"), "EUR")
        assert price / 3 == Money(Decimal("100.00"), "EUR")
        assert price / Decimal("1.5") == Money(Decimal("200.00"), "EUR")
        assert price / Money(Decimal("150.00"), "EUR") == Decimal("2")

    def test_division_error_cases(self) -> None:
        eur = Money(Decimal("100.00"), "EUR")
        usd = Money(Decimal("50.00"), "USD")
        with pytest.raises(CurrencyMismatchError):
            _ = eur / usd
        with pytest.raises(ZeroDivisionError):
            _ = eur / 0
        with pytest.raises(ZeroDivisionError):
            _ = eur / Decimal("0")
        with pytest.raises(ZeroDivisionError):
            _ = eur / Money.zero("EUR")
        with pytest.raises(ValueError, match="finite"):
            _ = eur / Decimal("NaN")
        with pytest.raises(TypeError):
            _ = eur / 2.0  # type: ignore[operator]
        with pytest.raises(TypeError):
            _ = eur / True  # type: ignore[operator]
        with pytest.raises(TypeError):
            _ = eur / "2"  # type: ignore[operator]

    def test_ordering_comparisons(self) -> None:
        low = Money(Decimal("10.00"), "GBP")
        high = Money(Decimal("20.00"), "GBP")
        same = Money(Decimal("10.0"), "GBP")
        other = Money(Decimal("10.00"), "EUR")

        assert low < high
        assert low <= high
        assert low <= same
        assert high > low
        assert high >= low
        assert low >= same
        assert not (high < low)
        assert not (low > high)

        with pytest.raises(CurrencyMismatchError):
            _ = low < other
        with pytest.raises(CurrencyMismatchError):
            _ = low <= other
        with pytest.raises(CurrencyMismatchError):
            _ = low > other
        with pytest.raises(CurrencyMismatchError):
            _ = low >= other

        with pytest.raises(TypeError):
            _ = low < Decimal("20.00")  # type: ignore[operator]
        with pytest.raises(TypeError):
            _ = low <= Decimal("20.00")  # type: ignore[operator]
        with pytest.raises(TypeError):
            _ = low > Decimal("20.00")  # type: ignore[operator]
        with pytest.raises(TypeError):
            _ = low >= Decimal("20.00")  # type: ignore[operator]

    def test_exception_hierarchy(self) -> None:
        assert issubclass(CurrencyMismatchError, MoneyError)
        assert issubclass(InvalidCurrencyError, MoneyError)
        assert issubclass(PriceParseError, MoneyError)
        assert issubclass(MoneyError, ValueError)


@pytest.mark.unit
class TestMarket:
    """Market value object invariants and registry."""

    def test_predefined_markets(self) -> None:
        assert Market(country="BR", currency="BRL", locale="pt-BR") == MARKET_BR
        assert Market(country="US", currency="USD", locale="en-US") == MARKET_US
        assert Market(country="PT", currency="EUR", locale="pt-PT") == MARKET_PT
        assert Market(country="ES", currency="EUR", locale="es-ES") == MARKET_ES
        assert Market(country="DE", currency="EUR", locale="de-DE") == MARKET_DE
        assert Market(country="GB", currency="GBP", locale="en-GB") == MARKET_GB
        assert Market(country="EU", currency="EUR", locale="de-DE") == MARKET_EU
        assert set(DEFAULT_MARKETS.keys()) == {"BR", "US", "PT", "ES", "DE", "GB", "EU"}

    def test_for_country_lookup(self) -> None:
        assert Market.for_country("BR") == MARKET_BR
        assert Market.for_country("PT") == MARKET_PT
        with pytest.raises(InvalidMarketError, match="Unknown market country"):
            Market.for_country("ZZ")

    @pytest.mark.parametrize("bad_country", ["", "B", "BRA", "br", "12", "B1"])
    def test_rejects_invalid_country_code(self, bad_country: str) -> None:
        with pytest.raises(InvalidMarketError, match="country"):
            Market(country=bad_country, currency="BRL", locale="pt-BR")

    def test_rejects_non_string_country_or_locale(self) -> None:
        with pytest.raises(InvalidMarketError, match="country"):
            Market(country=12, currency="BRL", locale="pt-BR")  # type: ignore[arg-type]
        with pytest.raises(InvalidMarketError, match="locale"):
            Market(country="BR", currency="BRL", locale=12)  # type: ignore[arg-type]

    def test_rejects_invalid_currency_in_market(self) -> None:
        with pytest.raises(InvalidCurrencyError):
            Market(country="BR", currency="INVALID", locale="pt-BR")

    @pytest.mark.parametrize("bad_locale", ["", "pt", "pt_BR", "PT-br", "pt-br", "por-BRA"])
    def test_rejects_invalid_locale_format(self, bad_locale: str) -> None:
        with pytest.raises(InvalidMarketError, match="locale"):
            Market(country="BR", currency="BRL", locale=bad_locale)

    def test_custom_market_is_hashable_and_immutable(self) -> None:
        market = Market(country="FR", currency="EUR", locale="fr-FR")
        assert hash(market) == hash(Market(country="FR", currency="EUR", locale="fr-FR"))
        with pytest.raises(AttributeError):
            market.currency = "USD"  # type: ignore[misc]


@pytest.mark.unit
class TestLocalePriceParsingAndFormatting:
    """Locale-aware price parsing and formatting across supported markets."""

    @pytest.mark.parametrize(
        ("raw", "market", "expected"),
        [
            ("R$ 1.299,90", MARKET_BR, Money(Decimal("1299.90"), "BRL")),
            ("R$1.299,90", MARKET_BR, Money(Decimal("1299.90"), "BRL")),
            ("R$\u00a01.299,90", MARKET_BR, Money(Decimal("1299.90"), "BRL")),
            ("BRL 1.299,90", MARKET_BR, Money(Decimal("1299.90"), "BRL")),
            ("1.299,90 BRL", MARKET_BR, Money(Decimal("1299.90"), "BRL")),
            ("1.299,90", MARKET_BR, Money(Decimal("1299.90"), "BRL")),
            ("1299,90", MARKET_BR, Money(Decimal("1299.90"), "BRL")),
            ("R$ 1.299", MARKET_BR, Money(Decimal("1299"), "BRL")),
            ("R$ 0,00", MARKET_BR, Money(Decimal("0.00"), "BRL")),
            ("$1,299.90", MARKET_US, Money(Decimal("1299.90"), "USD")),
            ("US$ 1,299.90", MARKET_US, Money(Decimal("1299.90"), "USD")),
            ("USD 1,299.90", MARKET_US, Money(Decimal("1299.90"), "USD")),
            ("1,299.90 USD", MARKET_US, Money(Decimal("1299.90"), "USD")),
            ("$249.99", MARKET_US, Money(Decimal("249.99"), "USD")),
            ("249,99 €", MARKET_PT, Money(Decimal("249.99"), "EUR")),
            ("1 299,90 €", MARKET_PT, Money(Decimal("1299.90"), "EUR")),
            ("1\u00a0299,90\u00a0€", MARKET_PT, Money(Decimal("1299.90"), "EUR")),
            ("€ 49,99", MARKET_PT, Money(Decimal("49.99"), "EUR")),
            ("€49,99", MARKET_ES, Money(Decimal("49.99"), "EUR")),
            ("1.299,90 €", MARKET_ES, Money(Decimal("1299.90"), "EUR")),
            ("1.299,90 €", MARKET_DE, Money(Decimal("1299.90"), "EUR")),
            ("EUR 249,99", MARKET_DE, Money(Decimal("249.99"), "EUR")),
            ("£199.99", MARKET_GB, Money(Decimal("199.99"), "GBP")),
            ("£ 1,199.99", MARKET_GB, Money(Decimal("1199.99"), "GBP")),
            ("GBP 199.99", MARKET_GB, Money(Decimal("199.99"), "GBP")),
            ("199.99 £", MARKET_GB, Money(Decimal("199.99"), "GBP")),
        ],
    )
    def test_parses_locale_price_strings(self, raw: str, market: Market, expected: Money) -> None:
        parsed = parse_price(raw, market)
        assert parsed == expected
        assert isinstance(parsed.amount, Decimal)

    def test_parses_with_locale_only_and_symbol_inference(self) -> None:
        assert parse_price("R$ 89,90", locale="pt-BR") == Money(Decimal("89.90"), "BRL")
        assert parse_price("89,90", locale="pt-BR") == Money(Decimal("89.90"), "BRL")
        assert parse_price("£199.99", locale="en-US") == Money(Decimal("199.99"), "GBP")
        assert parse_price("CAD 1,299.90", locale="en-US") == Money(Decimal("1299.90"), "CAD")
        assert parse_price("CA$ 1,299.90", locale="en-US") == Money(Decimal("1299.90"), "CAD")
        assert parse_price("$1,299.90", locale="en-US", currency="CAD") == Money(
            Decimal("1299.90"),
            "CAD",
        )
        assert parse_price("¥1,500", locale="en-US") == Money(Decimal("1500"), "JPY")
        assert parse_price("¥1,500", locale="en-US", currency="CNY") == Money(
            Decimal("1500"),
            "CNY",
        )

    def test_rejects_currency_mismatch_between_string_and_market(self) -> None:
        with pytest.raises(CurrencyMismatchError, match=r"EUR.*BRL"):
            parse_price("€ 49,99", MARKET_BR)
        with pytest.raises(CurrencyMismatchError, match=r"USD.*BRL"):
            parse_price("$49.99", MARKET_BR)
        with pytest.raises(CurrencyMismatchError, match=r"GBP.*USD"):
            parse_price("£199.99", MARKET_US)
        with pytest.raises(CurrencyMismatchError, match=r"EUR.*USD"):
            parse_price("EUR 49.99", locale="en-US", currency="USD")

    def test_rejects_ambiguous_or_missing_context(self) -> None:
        with pytest.raises(PriceParseError, match="market or locale"):
            parse_price("R$ 10,00")
        with pytest.raises(PriceParseError, match="Conflicting locale"):
            parse_price("R$ 10,00", MARKET_BR, locale="en-US")
        with pytest.raises(PriceParseError, match="Conflicting currency"):
            parse_price("R$ 10,00", MARKET_BR, currency="USD")
        with pytest.raises(PriceParseError, match="Unsupported locale"):
            parse_price("10,00", locale="fr-FR")

    def test_rejects_invalid_currency_argument_in_parse_price(self) -> None:
        with pytest.raises(InvalidCurrencyError):
            parse_price("10.00", locale="en-US", currency="FOO")

    def test_rejects_non_string_raw_price(self) -> None:
        with pytest.raises(TypeError, match="str"):
            parse_price(1299.90, MARKET_BR)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("raw", "market"),
        [
            ("", MARKET_BR),
            ("   ", MARKET_BR),
            ("R$", MARKET_BR),
            ("free", MARKET_US),
            ("-R$ 10,00", MARKET_BR),
            ("R$ -10,00", MARKET_BR),
            ("-10.00", MARKET_US),
            ("+10.00", MARKET_US),
            ("1.23", MARKET_BR),  # wrong locale: dot with 2 digits is not valid grouping
            ("1,23", MARKET_US),  # wrong locale: comma with 2 digits is not valid grouping
            ("1.2345,00", MARKET_BR),  # invalid 4-digit group
            ("1234.567,00", MARKET_BR),  # invalid 4-digit leading group
            ("١٢٣,٤٥", MARKET_BR),  # non-ASCII digits
            ("1.234 567,89", MARKET_PT),  # mixed grouping separators
            ("1,299,90", MARKET_BR),  # multiple decimal separators
            ("1.299.90", MARKET_US),  # multiple decimal separators
            (",90", MARKET_BR),  # missing integer part
            ("90,", MARKET_BR),  # trailing decimal separator
            (".90", MARKET_US),  # missing integer part
            ("90.", MARKET_US),  # trailing decimal separator
            ("R$ 10,00 EUR", MARKET_BR),  # two currency markers
            ("por 10,00", MARKET_BR),  # non-ISO prefix text
            ("10,00 off", MARKET_BR),  # non-ISO suffix text
            ("10.00.00", MARKET_US),
        ],
    )
    def test_rejects_malformed_price_strings(self, raw: str, market: Market) -> None:
        with pytest.raises(PriceParseError):
            parse_price(raw, market)

    @pytest.mark.parametrize(
        ("money", "market", "expected"),
        [
            (Money(Decimal("1299.90"), "BRL"), MARKET_BR, "R$ 1.299,90"),
            (Money(Decimal("1299.90"), "USD"), MARKET_US, "$1,299.90"),
            (Money(Decimal("1299.90"), "EUR"), MARKET_PT, "1 299,90 €"),
            (Money(Decimal("1299.90"), "EUR"), MARKET_ES, "1.299,90 €"),
            (Money(Decimal("1299.90"), "EUR"), MARKET_DE, "1.299,90 €"),
            (Money(Decimal("1299.90"), "GBP"), MARKET_GB, "£1,299.90"),
            (Money(Decimal("-25.50"), "BRL"), MARKET_BR, "-R$ 25,50"),
            (Money(Decimal("-25.50"), "USD"), MARKET_US, "-$25.50"),
            (Money(Decimal("-25.50"), "EUR"), MARKET_DE, "-25,50 €"),
            (Money(Decimal("-25.50"), "GBP"), MARKET_GB, "-£25.50"),
            (Money(Decimal("50"), "USD"), MARKET_US, "$50.00"),
            (Money(Decimal("-0.001"), "BRL"), MARKET_BR, "R$ 0,00"),
        ],
    )
    def test_formats_prices_by_market(self, money: Money, market: Market, expected: str) -> None:
        assert format_price(money, market) == expected
        assert money.format(market) == expected

    def test_accepts_redundant_consistent_market_and_locale_or_currency(self) -> None:
        parsed = parse_price("R$ 99,90", MARKET_BR, locale="pt-BR", currency="BRL")
        assert parsed == Money(Decimal("99.90"), "BRL")
        assert format_price(parsed, MARKET_BR, locale="pt-BR") == "R$ 99,90"

    def test_format_price_with_locale_and_non_default_currency(self) -> None:
        cad = Money(Decimal("1299.90"), "CAD")
        assert format_price(cad, locale="en-US") == "CAD 1,299.90"
        assert cad.format(locale="en-US") == "CAD 1,299.90"

        jpy = Money(Decimal("1500"), "JPY")
        assert format_price(jpy, locale="en-US") == "JPY 1,500"

        neg_cad = Money(Decimal("-45.00"), "CAD")
        assert format_price(neg_cad, locale="pt-BR") == "-CAD 45,00"

    def test_format_price_rejects_mismatched_market_or_invalid_args(self) -> None:
        usd = Money(Decimal("10.00"), "USD")
        with pytest.raises(CurrencyMismatchError, match=r"USD.*BRL"):
            format_price(usd, MARKET_BR)
        with pytest.raises(PriceParseError, match="market or locale"):
            format_price(usd)
        with pytest.raises(PriceParseError, match="Conflicting locale"):
            format_price(usd, MARKET_US, locale="pt-BR")
        with pytest.raises(PriceParseError, match="Unsupported locale"):
            format_price(usd, locale="fr-FR")

    def test_supported_locales_match_issue_scope(self) -> None:
        assert {"pt-BR", "en-US", "pt-PT", "es-ES", "de-DE", "en-GB"} <= set(SUPPORTED_LOCALES)


@pytest.mark.unit
def test_currency_symbol_and_its_position() -> None:
    assert currency_symbol(MARKET_BR) == ("R$", True)
    assert currency_symbol(MARKET_US) == ("$", True)
    assert currency_symbol(MARKET_PT) == ("€", False)
    with pytest.raises(TypeError, match="Market"):
        currency_symbol("BR")  # type: ignore[arg-type]
