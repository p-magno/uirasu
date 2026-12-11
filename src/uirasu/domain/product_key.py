"""Cascading Product Key resolution (ADR 0007).

A **Product Key** is the identity used to recognize that two **Offers** refer to the same
**Product**. It is resolved in priority order:

1. the retailer native identifier carried by the **Canonical URL** (for example an Amazon ASIN);
2. a deterministic normalized title signature, when no native identifier exists.

Every kind has a ``precedence`` so a higher-precedence layer (EAN/GTIN in ``v0.3.0``, curated
aliases on **Curated Items**) can be added without changing callers: ``resolve_product_key``
always returns the candidate with the highest precedence.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from uirasu.domain.url import CanonicalUrl

__all__ = [
    "NOISE_PHRASES",
    "NOISE_WORDS",
    "STOP_WORDS",
    "ProductKey",
    "ProductKeyError",
    "ProductKeyKind",
    "resolve_product_key",
    "title_signature",
]


class ProductKeyError(ValueError):
    """Raised when a Product Key cannot be built or resolved."""


class ProductKeyKind(StrEnum):
    """Where a Product Key came from; higher ``precedence`` wins during resolution."""

    NATIVE = "native"
    TITLE = "title"

    @property
    def precedence(self) -> int:
        """Resolution rank (a future EAN/GTIN kind ranks above ``NATIVE``)."""
        return _PRECEDENCE[self]


_PRECEDENCE: dict[ProductKeyKind, int] = {
    ProductKeyKind.NATIVE: 20,
    ProductKeyKind.TITLE: 10,
}

# Promotional words that never identify a product (Portuguese, Spanish, and English posts).
NOISE_WORDS: frozenset[str] = frozenset(
    {
        "oferta",
        "ofertas",
        "promo",
        "promocao",
        "promocoes",
        "promocion",
        "imperdivel",
        "cupom",
        "cupon",
        "coupon",
        "desconto",
        "descuento",
        "discount",
        "off",
        "sale",
        "deal",
        "deals",
        "baixou",
        "barato",
        "aproveite",
        "corre",
        "corram",
        "urgente",
        "relampago",
        "lancamento",
        "envio",
        "imediato",
        "frete",
        "gratis",
        "gratuito",
        "free",
        "shipping",
    }
)

# Multi-word promotional phrases removed before the single-word noise filter.
NOISE_PHRASES: tuple[tuple[str, ...], ...] = (
    ("black", "friday"),
    ("cyber", "monday"),
    ("prime", "day"),
    ("menor", "preco"),
    ("pronta", "entrega"),
    ("queima", "de", "estoque"),
    ("lowest", "price"),
)

# Function words with no identity (Portuguese, Spanish, and English).
STOP_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "o",
        "as",
        "os",
        "ao",
        "aos",
        "de",
        "da",
        "do",
        "das",
        "dos",
        "e",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "com",
        "para",
        "pra",
        "por",
        "um",
        "uma",
        "el",
        "la",
        "los",
        "las",
        "y",
        "con",
        "del",
        "the",
        "and",
        "with",
        "for",
        "of",
        "an",
        "in",
        "by",
    }
)

_CURRENCY_PREFIX_RE = re.compile(
    r"(?:r\$|us\$|u\$|\$|€|£|\bbrl\b|\busd\b|\beur\b|\bgbp\b)\s*\d[\d.,]*"
)
_CURRENCY_SUFFIX_RE = re.compile(r"\d[\d.,]*\s*(?:€|£|\breais\b|\beuros?\b|\bdollars?\b)")
_PERCENT_RE = re.compile(r"\d+(?:[.,]\d+)?\s*%")
_DECIMAL_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")
# Units and multipliers only join a number that is a whole token ("12 gb" -> "12gb"), never
# the digits inside a model code ("ab12 gb" stays two tokens), so token order never changes
# the signature.
_INCHES_RE = re.compile(
    r"(?<![a-z0-9.])(\d+(?:\.\d+)?)\s*"
    r"(?:\"|''|polegadas?\b|pol\b|inches\b|inch\b|in\b)"
)
_UNIT_RE = re.compile(
    r"(?<![a-z0-9.])(\d+(?:\.\d+)?)\s+(tb|gb|mb|kb|ghz|mhz|hz|mah|wh|w|v|mm|cm|ms|ml|kg|g|l|fps|rpm)\b"
)
_MULTIPLIER_RE = re.compile(r"(?<![a-z0-9.])(\d+)\s*[x\u00d7]\s*(?=\d)")
_NON_TOKEN_RE = re.compile(r"[^a-z0-9.]+")
_STRAY_DOT_RE = re.compile(r"(?<!\d)\.|\.(?!\d)")
_NATIVE_VALUE_RE = re.compile(r"^[a-z0-9_]+:\S+$")


def _fold(text: str) -> str:
    """Lowercase ASCII-ish text: diacritics stripped, compatibility forms and quotes unified."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.casefold().replace("”", '"').replace("“", '"').replace("″", '"')


def _drop_phrases(tokens: list[str]) -> list[str]:
    kept: list[str] = []
    i = 0
    while i < len(tokens):
        for phrase in NOISE_PHRASES:
            if tuple(tokens[i : i + len(phrase)]) == phrase:
                i += len(phrase)
                break
        else:
            kept.append(tokens[i])
            i += 1
    return kept


def _signature_pass(title: str) -> str:
    text = _fold(title)
    text = _CURRENCY_PREFIX_RE.sub(" ", text)
    text = _CURRENCY_SUFFIX_RE.sub(" ", text)
    text = _PERCENT_RE.sub(" ", text)
    text = _DECIMAL_COMMA_RE.sub(".", text)
    text = _INCHES_RE.sub(r"\1in ", text)
    text = _UNIT_RE.sub(r"\1\2", text)
    text = _MULTIPLIER_RE.sub(r"\1x", text)
    text = _NON_TOKEN_RE.sub(" ", text)
    text = _STRAY_DOT_RE.sub(" ", text)
    tokens = _drop_phrases(text.split())
    identity = {t for t in tokens if t not in NOISE_WORDS and t not in STOP_WORDS}
    if not identity:
        raise ProductKeyError(f"Title has no identifying tokens: {title!r}")
    return " ".join(sorted(identity))


def title_signature(title: str) -> str:
    """Deterministic, order-insensitive signature of a product title.

    Diacritics, case, prices, discounts, promotional noise, and function words are removed;
    model numbers and capacity tokens (``500gb`` vs ``1tb``, ``4070`` vs ``4070 ti``) are kept
    as whole tokens. The result is the sorted set of remaining tokens joined by spaces.

    Sorting can place a bare number next to a bare unit (``"Mouse G 502"`` -> ``"502 g mouse"``),
    which a second pass would join, so passes repeat until the text stops changing. Every
    changing pass removes or merges tokens, so the loop ends, and the result is idempotent.

    Raises:
        ProductKeyError: if ``title`` is not a string or has no identifying token left.
    """
    if not isinstance(title, str):
        raise ProductKeyError(f"Expected title string, got {type(title).__name__}.")
    signature = _signature_pass(title)
    while (next_pass := _signature_pass(signature)) != signature:
        signature = next_pass
    return signature


@dataclass(frozen=True, slots=True)
class ProductKey:
    """Validated Product Key: a ``kind`` and its canonical ``value``."""

    kind: ProductKeyKind
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.kind, ProductKeyKind):
            raise ProductKeyError(f"kind must be a ProductKeyKind, got {self.kind!r}.")
        if not isinstance(self.value, str) or not self.value.strip():
            raise ProductKeyError("value must be a non-empty string.")
        if self.kind is ProductKeyKind.NATIVE and not _NATIVE_VALUE_RE.match(self.value):
            raise ProductKeyError(
                f"Native value must be 'retailer:native_id' without whitespace: {self.value!r}"
            )
        if self.kind is ProductKeyKind.TITLE and title_signature(self.value) != self.value:
            raise ProductKeyError(
                f"Title value must already be a signature; use title_signature(): {self.value!r}"
            )

    def __str__(self) -> str:
        return f"{self.kind}:{self.value}"


def resolve_product_key(
    *,
    url: CanonicalUrl | None = None,
    title: str | None = None,
    extra_keys: Iterable[ProductKey] = (),
) -> ProductKey:
    """Resolve the highest-precedence Product Key available for an Offer.

    ``extra_keys`` is the seam for higher layers (EAN/GTIN in ``v0.3.0``) and curated aliases.
    The title is only read when no other key exists, so a noisy post title never blocks an
    Offer that already has a native identifier.

    Raises:
        ProductKeyError: if no key can be resolved.
    """
    candidates = list(extra_keys)
    for key in candidates:
        if not isinstance(key, ProductKey):
            raise ProductKeyError(f"extra_keys must contain ProductKey values, got {key!r}.")
    if url is not None and url.native_key is not None:
        candidates.append(ProductKey(ProductKeyKind.NATIVE, url.native_key))
    if not candidates and title is not None:
        candidates.append(ProductKey(ProductKeyKind.TITLE, title_signature(title)))
    if not candidates:
        raise ProductKeyError("No retailer native ID or title available to resolve a Product Key.")
    return max(candidates, key=lambda k: k.kind.precedence)
