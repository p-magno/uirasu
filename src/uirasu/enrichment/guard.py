"""Pure checks on proposed public copy (ADR 0020)."""

import re
import unicodedata

from uirasu.domain.money import Market, Money, PriceParseError, format_price, parse_price

_UNSAFE = re.compile(
    r"@|//|(?:https?|mailto|tg|ftp|tel):|www\.|[\w-][.\u3002][^\W\d_]|"
    r"cupom|cupons|coupon|voucher|promo\s*code|c[oó]digo",
    re.I,
)
# No sign: the hyphen of "RTX-4060" belongs to the name.
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def _is_price(number: str, price: Money, market: Market) -> bool:
    """Read ``number`` with the market's separators and compare the exact value."""
    try:
        return parse_price(number, market).amount == price.amount
    except PriceParseError:
        return False


def _without_displayed_price(text: str, price: Money, market: Market) -> str:
    """Drop the price as the alert shows it: some markets group thousands with a space."""
    shown = format_price(price, market)
    digits = [i for i, c in enumerate(shown) if c.isdigit()]
    shown = shown[digits[0] : digits[-1] + 1]  # without the currency
    return re.sub(rf"(?<!\d)(?<!\d[.,]){re.escape(shown)}(?![.,]?\d)", " ", text)


def safe_summary(
    text: str | None, title: str, price: Money, market: Market, *, coupon: str | None = None
) -> str | None:
    """Keep numbers written the same way in the title, or worth exactly the price."""
    if not text or len(text) > 200 or not text.isprintable():
        return None
    normalized = unicodedata.normalize("NFKC", text)
    if coupon and coupon.casefold() in normalized.casefold():
        return None
    if _UNSAFE.search(normalized) or any(c.isnumeric() and not c.isdecimal() for c in text):
        return None
    titled = set(_NUMBER.findall(title))
    for number in _NUMBER.findall(_without_displayed_price(normalized, price, market)):
        if number not in titled and not _is_price(number, price, market):
            return None
    return text.strip() or None
