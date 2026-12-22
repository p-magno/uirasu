"""Pure checks on proposed public copy (ADR 0020)."""

import re
import unicodedata

_UNSAFE = re.compile(
    r"@|://|//|https?:|www\.|[\w-]\.[^\W\d_]|cupom|cupons|coupon|voucher|promo\s*code|c[oó]digo",
    re.I,
)
_NUMBER = re.compile(r"[+-]?\d+(?:[.,]\d+)*")


def _numbers(text: str) -> set[str]:
    return {m.replace(",", ".") for m in _NUMBER.findall(text)}


def safe_summary(text: str | None, title: str, price: str) -> str | None:
    """Match whole numeric tokens, including decimals, never substrings."""
    if not text or len(text) > 200 or not text.isprintable():
        return None
    normalized = unicodedata.normalize("NFKC", text)
    if _UNSAFE.search(normalized) or any(c.isnumeric() and not c.isdecimal() for c in text):
        return None
    if not _numbers(normalized) <= _numbers(title) | _numbers(price):
        return None
    return text.strip() or None
