"""Money, Market, and locale-aware price parsing and formatting.

Pure standard-library domain module (ADR 0004, ADR 0010, ADR 0013).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from types import MappingProxyType

# Active ISO 4217 currency codes mapped to their standard minor-unit exponent.
ISO_4217_MINOR_UNITS: Mapping[str, int] = MappingProxyType(
    {
        "AED": 2,
        "AFN": 2,
        "ALL": 2,
        "AMD": 2,
        "ANG": 2,
        "AOA": 2,
        "ARS": 2,
        "AUD": 2,
        "AWG": 2,
        "AZN": 2,
        "BAM": 2,
        "BBD": 2,
        "BDT": 2,
        "BGN": 2,
        "BHD": 3,
        "BIF": 0,
        "BMD": 2,
        "BND": 2,
        "BOB": 2,
        "BRL": 2,
        "BSD": 2,
        "BTN": 2,
        "BWP": 2,
        "BYN": 2,
        "BZD": 2,
        "CAD": 2,
        "CDF": 2,
        "CHF": 2,
        "CLF": 4,
        "CLP": 0,
        "CNY": 2,
        "COP": 2,
        "CRC": 2,
        "CUC": 2,
        "CUP": 2,
        "CVE": 2,
        "CZK": 2,
        "DJF": 0,
        "DKK": 2,
        "DOP": 2,
        "DZD": 2,
        "EGP": 2,
        "ERN": 2,
        "ETB": 2,
        "EUR": 2,
        "FJD": 2,
        "FKP": 2,
        "GBP": 2,
        "GEL": 2,
        "GHS": 2,
        "GIP": 2,
        "GMD": 2,
        "GNF": 0,
        "GTQ": 2,
        "GYD": 2,
        "HKD": 2,
        "HNL": 2,
        "HTG": 2,
        "HUF": 2,
        "IDR": 2,
        "ILS": 2,
        "INR": 2,
        "IQD": 3,
        "IRR": 2,
        "ISK": 0,
        "JMD": 2,
        "JOD": 3,
        "JPY": 0,
        "KES": 2,
        "KGS": 2,
        "KHR": 2,
        "KMF": 0,
        "KPW": 2,
        "KRW": 0,
        "KWD": 3,
        "KYD": 2,
        "KZT": 2,
        "LAK": 2,
        "LBP": 2,
        "LKR": 2,
        "LRD": 2,
        "LSL": 2,
        "LYD": 3,
        "MAD": 2,
        "MDL": 2,
        "MGA": 2,
        "MKD": 2,
        "MMK": 2,
        "MNT": 2,
        "MOP": 2,
        "MRU": 2,
        "MUR": 2,
        "MVR": 2,
        "MWK": 2,
        "MXN": 2,
        "MYR": 2,
        "MZN": 2,
        "NAD": 2,
        "NGN": 2,
        "NIO": 2,
        "NOK": 2,
        "NPR": 2,
        "NZD": 2,
        "OMR": 3,
        "PAB": 2,
        "PEN": 2,
        "PGK": 2,
        "PHP": 2,
        "PKR": 2,
        "PLN": 2,
        "PYG": 0,
        "QAR": 2,
        "RON": 2,
        "RSD": 2,
        "RUB": 2,
        "RWF": 0,
        "SAR": 2,
        "SBD": 2,
        "SCR": 2,
        "SDG": 2,
        "SEK": 2,
        "SGD": 2,
        "SHP": 2,
        "SLE": 2,
        "SOS": 2,
        "SRD": 2,
        "SSP": 2,
        "STN": 2,
        "SVC": 2,
        "SYP": 2,
        "SZL": 2,
        "THB": 2,
        "TJS": 2,
        "TMT": 2,
        "TND": 3,
        "TOP": 2,
        "TRY": 2,
        "TTD": 2,
        "TWD": 2,
        "TZS": 2,
        "UAH": 2,
        "UGX": 0,
        "USD": 2,
        "UYU": 2,
        "UZS": 2,
        "VED": 2,
        "VES": 2,
        "VND": 0,
        "VUV": 0,
        "WST": 2,
        "XAF": 0,
        "XCD": 2,
        "XCG": 2,
        "XOF": 0,
        "XPF": 0,
        "YER": 2,
        "ZAR": 2,
        "ZMW": 2,
        "ZWG": 2,
    }
)


class MoneyError(ValueError):
    """Base error for monetary domain invariant violations."""


class CurrencyMismatchError(MoneyError):
    """Raised when an operation mixes incompatible ISO 4217 currencies."""


class InvalidCurrencyError(MoneyError):
    """Raised when a currency code is not a valid uppercase ISO 4217 code."""


class PriceParseError(MoneyError):
    """Raised when a localized price string cannot be parsed cleanly."""


class InvalidMarketError(ValueError):
    """Raised when a Market definition or lookup uses invalid fields."""


def _validate_currency(currency: str) -> str:
    if not isinstance(currency, str) or currency not in ISO_4217_MINOR_UNITS:
        raise InvalidCurrencyError(
            f"Currency must be an uppercase ISO 4217 code, got {currency!r}",
        )
    return currency


def _validate_scalar_factor(value: bool | float | int | Decimal) -> Decimal:
    if isinstance(value, (bool, float)):
        raise TypeError(
            f"Monetary arithmetic requires Decimal or int, got {type(value).__name__}",
        )
    if isinstance(value, int):
        return Decimal(value)
    if not value.is_finite():
        raise ValueError("Monetary arithmetic requires a finite Decimal")
    return value


def _is_ascii_digits(text: str) -> bool:
    return bool(text) and text.isascii() and text.isdigit()


@dataclass(frozen=True, slots=True)
class Money:
    """Exact monetary amount paired with an ISO 4217 currency code."""

    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Decimal):
            raise TypeError(f"Money.amount must be a Decimal, got {type(self.amount).__name__}")
        if not self.amount.is_finite():
            raise ValueError(f"Money.amount must be a finite Decimal, got {self.amount!r}")
        _validate_currency(self.currency)
        if self.amount.is_zero() and self.amount.is_signed():
            object.__setattr__(self, "amount", self.amount + Decimal(0))

    @classmethod
    def zero(cls, currency: str) -> Money:
        """Return a zero Money value quantized to the currency's minor units."""
        valid_currency = _validate_currency(currency)
        minor_units = ISO_4217_MINOR_UNITS[valid_currency]
        quantum = Decimal(10) ** (-minor_units)
        return cls(Decimal(0).quantize(quantum), valid_currency)

    @property
    def minor_units(self) -> int:
        """Standard ISO 4217 decimal precision for this currency."""
        return ISO_4217_MINOR_UNITS[self.currency]

    @property
    def is_positive(self) -> bool:
        """Return True when the amount is strictly greater than zero."""
        return self.amount > 0

    @property
    def is_zero(self) -> bool:
        """Return True when the amount equals zero."""
        return self.amount == 0

    @property
    def is_negative(self) -> bool:
        """Return True when the amount is strictly less than zero."""
        return self.amount < 0

    def quantized(self, rounding: str = ROUND_HALF_UP) -> Money:
        """Return a copy rounded to the currency's ISO 4217 minor-unit scale."""
        quantum = Decimal(10) ** (-self.minor_units)
        return Money(self.amount.quantize(quantum, rounding=rounding), self.currency)

    def format(self, market: Market | None = None, *, locale: str | None = None) -> str:
        """Render this monetary amount in a locale-aware string format."""
        return format_price(self, market, locale=locale)

    def _require_same_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise CurrencyMismatchError(
                f"Cannot operate across mismatched currencies: {self.currency} vs {other.currency}",
            )

    def __add__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return Money(self.amount - other.amount, self.currency)

    def __mul__(self, other: object) -> Money:
        if isinstance(other, (bool, float, int, Decimal)):
            factor = _validate_scalar_factor(other)
            return Money(self.amount * factor, self.currency)
        return NotImplemented

    def __rmul__(self, other: object) -> Money:
        return self.__mul__(other)

    def __truediv__(self, other: object) -> Money | Decimal:
        if isinstance(other, Money):
            self._require_same_currency(other)
            if other.amount == 0:
                raise ZeroDivisionError("Cannot divide Money by zero")
            return self.amount / other.amount
        if isinstance(other, (bool, float, int, Decimal)):
            divisor = _validate_scalar_factor(other)
            if divisor == 0:
                raise ZeroDivisionError("Cannot divide Money by zero")
            return Money(self.amount / divisor, self.currency)
        return NotImplemented

    def __neg__(self) -> Money:
        return Money(-self.amount, self.currency)

    def __pos__(self) -> Money:
        return self

    def __abs__(self) -> Money:
        return Money(abs(self.amount), self.currency)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return self.amount < other.amount

    def __le__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return self.amount <= other.amount

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return self.amount > other.amount

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        self._require_same_currency(other)
        return self.amount >= other.amount

    def __str__(self) -> str:
        return f"{self.currency} {self.amount}"


@dataclass(frozen=True, slots=True)
class Market:
    """Commercial region defined by country, primary currency, and language locale."""

    country: str
    currency: str
    locale: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.country, str)
            or len(self.country) != 2
            or not self.country.isascii()
            or not self.country.isalpha()
            or not self.country.isupper()
        ):
            raise InvalidMarketError(
                f"Market.country must be a 2-letter uppercase ISO code, got {self.country!r}",
            )
        _validate_currency(self.currency)
        if not _is_valid_locale_tag(self.locale):
            raise InvalidMarketError(
                f"Market.locale must follow BCP 47 'll-RR' format, got {self.locale!r}",
            )

    @classmethod
    def for_country(cls, country: str) -> Market:
        """Look up a predefined Market by its 2-letter uppercase country/region code."""
        market = DEFAULT_MARKETS.get(country)
        if market is None:
            raise InvalidMarketError(f"Unknown market country code: {country!r}")
        return market


def _is_valid_locale_tag(locale: object) -> bool:
    if not isinstance(locale, str) or len(locale) != 5 or locale[2] != "-":
        return False
    language, region = locale[:2], locale[3:]
    return (
        language.isascii()
        and language.isalpha()
        and language.islower()
        and region.isascii()
        and region.isalpha()
        and region.isupper()
    )


MARKET_BR = Market(country="BR", currency="BRL", locale="pt-BR")
MARKET_US = Market(country="US", currency="USD", locale="en-US")
MARKET_PT = Market(country="PT", currency="EUR", locale="pt-PT")
MARKET_ES = Market(country="ES", currency="EUR", locale="es-ES")
MARKET_DE = Market(country="DE", currency="EUR", locale="de-DE")
MARKET_GB = Market(country="GB", currency="GBP", locale="en-GB")
MARKET_EU = Market(country="EU", currency="EUR", locale="de-DE")

DEFAULT_MARKETS: Mapping[str, Market] = MappingProxyType(
    {
        "BR": MARKET_BR,
        "US": MARKET_US,
        "PT": MARKET_PT,
        "ES": MARKET_ES,
        "DE": MARKET_DE,
        "GB": MARKET_GB,
        "EU": MARKET_EU,
    }
)


@dataclass(frozen=True, slots=True)
class _LocaleSpec:
    locale: str
    default_currency: str
    decimal_sep: str
    grouping_seps: tuple[str, ...]
    format_thousands_sep: str
    symbol: str
    symbol_position: str  # "prefix" | "suffix"
    symbol_space: bool


_COMMA_DECIMAL_GROUPING = (".", " ", "\u00a0", "\u202f")
_DOT_DECIMAL_GROUPING = (",", " ", "\u00a0", "\u202f")

_LOCALE_SPECS: Mapping[str, _LocaleSpec] = MappingProxyType(
    {
        "pt-BR": _LocaleSpec(
            locale="pt-BR",
            default_currency="BRL",
            decimal_sep=",",
            grouping_seps=_COMMA_DECIMAL_GROUPING,
            format_thousands_sep=".",
            symbol="R$",
            symbol_position="prefix",
            symbol_space=True,
        ),
        "en-US": _LocaleSpec(
            locale="en-US",
            default_currency="USD",
            decimal_sep=".",
            grouping_seps=_DOT_DECIMAL_GROUPING,
            format_thousands_sep=",",
            symbol="$",
            symbol_position="prefix",
            symbol_space=False,
        ),
        "pt-PT": _LocaleSpec(
            locale="pt-PT",
            default_currency="EUR",
            decimal_sep=",",
            grouping_seps=_COMMA_DECIMAL_GROUPING,
            format_thousands_sep=" ",
            symbol="€",
            symbol_position="suffix",
            symbol_space=True,
        ),
        "es-ES": _LocaleSpec(
            locale="es-ES",
            default_currency="EUR",
            decimal_sep=",",
            grouping_seps=_COMMA_DECIMAL_GROUPING,
            format_thousands_sep=".",
            symbol="€",
            symbol_position="suffix",
            symbol_space=True,
        ),
        "de-DE": _LocaleSpec(
            locale="de-DE",
            default_currency="EUR",
            decimal_sep=",",
            grouping_seps=_COMMA_DECIMAL_GROUPING,
            format_thousands_sep=".",
            symbol="€",
            symbol_position="suffix",
            symbol_space=True,
        ),
        "en-GB": _LocaleSpec(
            locale="en-GB",
            default_currency="GBP",
            decimal_sep=".",
            grouping_seps=_DOT_DECIMAL_GROUPING,
            format_thousands_sep=",",
            symbol="£",
            symbol_position="prefix",
            symbol_space=False,
        ),
    }
)

SUPPORTED_LOCALES: tuple[str, ...] = tuple(_LOCALE_SPECS.keys())

# Ordered longest-first so multi-character symbols (e.g., "R$", "US$") match before "$".
_SYMBOL_TO_CURRENCIES: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("US$", "USD", frozenset({"USD"})),
    ("CA$", "CAD", frozenset({"CAD"})),
    ("AU$", "AUD", frozenset({"AUD"})),
    ("R$", "BRL", frozenset({"BRL"})),
    ("C$", "CAD", frozenset({"CAD"})),
    ("A$", "AUD", frozenset({"AUD"})),
    (
        "$",
        "USD",
        frozenset({"USD", "CAD", "AUD", "NZD", "MXN", "SGD", "HKD", "ARS", "CLP", "COP", "UYU"}),
    ),
    ("€", "EUR", frozenset({"EUR"})),
    ("£", "GBP", frozenset({"GBP"})),
    ("¥", "JPY", frozenset({"JPY", "CNY"})),
)

_SYMBOL_LOOKUP: Mapping[str, tuple[str, frozenset[str]]] = MappingProxyType(
    {symbol: (default, compatible) for symbol, default, compatible in _SYMBOL_TO_CURRENCIES}
)


def _resolve_locale_spec(market: Market | None, locale: str | None) -> _LocaleSpec:
    if market is None and locale is None:
        raise PriceParseError("Either market or locale must be provided")
    if market is not None and locale is not None and locale != market.locale:
        raise PriceParseError(
            f"Conflicting locale {locale!r} for market {market.country} ({market.locale!r})",
        )
    effective_locale = market.locale if market is not None else locale
    spec = _LOCALE_SPECS.get(effective_locale or "")
    if spec is None:
        raise PriceParseError(f"Unsupported locale: {effective_locale!r}")
    return spec


def _extract_prefix_marker(text: str) -> tuple[str, str | None]:
    for symbol, _, _ in _SYMBOL_TO_CURRENCIES:
        if text.startswith(symbol):
            return text[len(symbol) :].strip(), symbol
    if len(text) > 3 and text[:3] in ISO_4217_MINOR_UNITS and text[3].isspace():
        return text[3:].strip(), text[:3]
    return text, None


def _extract_suffix_marker(text: str) -> tuple[str, str | None]:
    for symbol, _, _ in _SYMBOL_TO_CURRENCIES:
        if text.endswith(symbol):
            return text[: -len(symbol)].strip(), symbol
    if len(text) > 3 and text[-3:] in ISO_4217_MINOR_UNITS and text[-4].isspace():
        return text[:-3].strip(), text[-3:]
    return text, None


def _resolve_parsed_currency(
    marker: str | None,
    expected_currency: str | None,
    locale_default: str,
) -> str:
    if marker is None:
        return expected_currency if expected_currency is not None else locale_default
    if marker in ISO_4217_MINOR_UNITS:
        if expected_currency is not None and marker != expected_currency:
            raise CurrencyMismatchError(
                f"Price string specifies {marker}, expected {expected_currency}",
            )
        return marker
    default_currency, compatible = _SYMBOL_LOOKUP[marker]
    if expected_currency is not None:
        if expected_currency in compatible:
            return expected_currency
        raise CurrencyMismatchError(
            f"Price string specifies {default_currency} ({marker!r}), expected {expected_currency}",
        )
    return default_currency


def _parse_integer_part(int_part: str, grouping_seps: tuple[str, ...]) -> str:
    if _is_ascii_digits(int_part):
        return int_part
    used_seps = [sep for sep in grouping_seps if sep in int_part]
    if len(used_seps) != 1:
        raise PriceParseError(f"Invalid integer grouping in price: {int_part!r}")
    groups = int_part.split(used_seps[0])
    head, tail = groups[0], groups[1:]
    if not (_is_ascii_digits(head) and 1 <= len(head) <= 3):
        raise PriceParseError(f"Invalid leading digit group in price: {int_part!r}")
    for group in tail:
        if not (_is_ascii_digits(group) and len(group) == 3):
            raise PriceParseError(f"Invalid thousands digit group in price: {int_part!r}")
    return "".join(groups)


def _parse_localized_number(number_text: str, spec: _LocaleSpec) -> Decimal:
    if not number_text or number_text[0] in {"-", "+"}:
        raise PriceParseError(f"Invalid price number: {number_text!r}")
    parts = number_text.split(spec.decimal_sep)
    if len(parts) > 2:
        raise PriceParseError(f"Multiple decimal separators in price: {number_text!r}")
    int_part = parts[0]
    if not int_part:
        raise PriceParseError(f"Missing integer digits in price: {number_text!r}")
    clean_int = _parse_integer_part(int_part, spec.grouping_seps)
    if len(parts) == 2:
        frac_part = parts[1]
        if not _is_ascii_digits(frac_part):
            raise PriceParseError(f"Invalid fractional digits in price: {number_text!r}")
        return Decimal(f"{clean_int}.{frac_part}")
    return Decimal(clean_int)


def parse_price(
    raw: str,
    market: Market | None = None,
    *,
    locale: str | None = None,
    currency: str | None = None,
) -> Money:
    """Parse a locale-formatted price string into an exact Money value.

    Supports ``pt-BR``, ``en-US``, ``pt-PT``, ``es-ES``, ``de-DE``, and ``en-GB``.
    Raises ``CurrencyMismatchError`` if an explicit symbol or ISO code in ``raw``
    conflicts with the expected market/currency, and ``PriceParseError`` on malformed
    or negative price strings.
    """
    if not isinstance(raw, str):
        raise TypeError(f"Price input must be a str, got {type(raw).__name__}")
    spec = _resolve_locale_spec(market, locale)
    if currency is not None:
        _validate_currency(currency)
    if market is not None and currency is not None and currency != market.currency:
        raise PriceParseError(
            f"Conflicting currency {currency!r} for market {market.country} ({market.currency!r})",
        )
    expected_currency = market.currency if market is not None else currency

    stripped = raw.strip()
    if not stripped:
        raise PriceParseError("Price string must not be empty")

    after_prefix, prefix_marker = _extract_prefix_marker(stripped)
    number_text, suffix_marker = _extract_suffix_marker(after_prefix)
    if prefix_marker is not None and suffix_marker is not None:
        raise PriceParseError(f"Price string contains multiple currency markers: {raw!r}")

    marker = prefix_marker if prefix_marker is not None else suffix_marker
    resolved_currency = _resolve_parsed_currency(marker, expected_currency, spec.default_currency)
    amount = _parse_localized_number(number_text, spec)
    return Money(amount, resolved_currency)


def currency_symbol(market: Market) -> tuple[str, bool]:
    """The currency symbol of ``market``'s locale and whether it comes before the number."""
    if not isinstance(market, Market):
        raise TypeError(f"expected Market, got {type(market).__name__}")
    spec = _resolve_locale_spec(market, None)
    return spec.symbol, spec.symbol_position == "prefix"


def _group_integer_digits(digits: str, separator: str) -> str:
    remainder = len(digits) % 3
    groups = [digits[:remainder]] if remainder else []
    groups.extend(digits[idx : idx + 3] for idx in range(remainder, len(digits), 3))
    return separator.join(groups)


def format_price(
    money: Money,
    market: Market | None = None,
    *,
    locale: str | None = None,
) -> str:
    """Format a Money value according to a Market or supported locale."""
    spec = _resolve_locale_spec(market, locale)
    if market is not None and money.currency != market.currency:
        raise CurrencyMismatchError(
            f"Cannot format {money.currency} for market {market.country} ({market.currency})",
        )
    quantized = money.quantized()
    sign = "-" if quantized.is_negative else ""
    fixed = f"{abs(quantized.amount):f}"
    if "." in fixed:
        int_digits, frac_digits = fixed.split(".", maxsplit=1)
        grouped = _group_integer_digits(int_digits, spec.format_thousands_sep)
        formatted_number = f"{grouped}{spec.decimal_sep}{frac_digits}"
    else:
        formatted_number = _group_integer_digits(fixed, spec.format_thousands_sep)

    if quantized.currency != spec.default_currency:
        return f"{sign}{quantized.currency} {formatted_number}"

    spacer = " " if spec.symbol_space else ""
    if spec.symbol_position == "prefix":
        return f"{sign}{spec.symbol}{spacer}{formatted_number}"
    return f"{sign}{formatted_number}{spacer}{spec.symbol}"
