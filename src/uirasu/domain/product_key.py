"""Cascading Product Key resolution (ADR 0007).

A **Product Key** is the identity used to recognize that two **Offers** refer to the same
**Product**. It is resolved in priority order:

1. a valid, globally unique GS1 barcode (GTIN: EAN-13, UPC-A, EAN-8, GTIN-14) from an official
   retail API, which unifies the same product across stores (see ``uirasu.domain.gtin``);
2. the retailer native identifier carried by the **Canonical URL** (for example an Amazon ASIN);
3. a deterministic normalized title signature, when neither exists.

An invalid barcode is ignored, so the Offer falls back to the native identifier or the title.
Every kind has a ``precedence``, so other layers (curated aliases on **Curated Items**) can be
added without changing callers: ``resolve_product_key`` always returns the candidate with the
highest precedence.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from uirasu.domain.gtin import normalize_gtin
from uirasu.domain.url import CanonicalUrl

__all__ = [
    "NOISE_PHRASES",
    "NOISE_WORDS",
    "STOP_WORDS",
    "ProductKey",
    "ProductKeyError",
    "ProductKeyKind",
    "is_title_signature",
    "resolve_product_key",
    "title_signature",
]


class ProductKeyError(ValueError):
    """Raised when a Product Key cannot be built or resolved."""


class ProductKeyKind(StrEnum):
    """Where a Product Key came from; higher ``precedence`` wins during resolution."""

    GTIN = "gtin"
    NATIVE = "native"
    TITLE = "title"

    @property
    def precedence(self) -> int:
        """Resolution rank: a cross-store GTIN, then a store's native ID, then the title."""
        return _PRECEDENCE[self]


_PRECEDENCE: dict[ProductKeyKind, int] = {
    ProductKeyKind.GTIN: 30,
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

# Multi-letter function words with no identity (Portuguese, Spanish, and English). Single letters
# are kept on purpose: they tell "USB-A" from "USB-C" and "Galaxy A 55" from "Galaxy 55".
STOP_WORDS: frozenset[str] = frozenset(
    {
        "as",
        "os",
        "ao",
        "aos",
        "de",
        "da",
        "do",
        "das",
        "dos",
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

# Every pattern that starts with a number has a lookbehind so it can only start at the first digit
# of a number: without it, a long digit run makes the engine retry from each digit (quadratic).
_NUMBER_START = r"(?<![a-z0-9.,])"
_UNIT_SUFFIX = r"(tb|gb|mb|kb|ghz|mhz|hz|mah|wh|w|v|mm|cm|ms|ml|kg|g|l|fps|rpm)\b"
_CURRENCY_PREFIX_RE = re.compile(
    r"(?:r\$|us\$|u\$|\$|€|£|\bbrl\b|\busd\b|\beur\b|\bgbp\b)\s*"
    # A capacity such as "USD 128GB" must keep its digits, even with a spaced unit.
    + r"(?!\d[\d.,]* ?"
    + _UNIT_SUFFIX
    + r")\d[\d.,]*"
)
_CURRENCY_SUFFIX_RE = re.compile(
    _NUMBER_START
    + r"\d[\d.,]*\s*(?:€|£|\breais\b|\beuros?\b|\bdollars?\b|\bbrl\b|\busd\b|\beur\b|\bgbp\b)"
)
# Only discounts are noise ("15% OFF", "-15%", "15% de desconto"); other percentages identify the
# product (a 65% keyboard is not a 75% keyboard, 70% chocolate is not 85%) and become "65pct".
# A minus sign is a discount only when it is glued to the number and starts a word ("-15%"); a
# spaced dash is a separator ("Keychron - 65%") and a dash between numbers is a range ("70%-85%").
_DISCOUNT_RE = re.compile(
    r"(?:(?<![^\s(\[])-" + _NUMBER_START + r"\d+(?:[.,]\d+)?\s*%)"
    r"|(?:" + _NUMBER_START + r"\d+(?:[.,]\d+)?\s*%\s*"
    r"(?:off\b|de\s+desconto\b|desconto\b|de\s+descuento\b|descuento\b|discount\b))"
)
_PERCENT_RE = re.compile(_NUMBER_START + r"(\d+(?:[.,]\d+)?)\s*%")
_DECIMAL_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")
# Units and multipliers only join a number that is a whole token ("12 gb" -> "12gb"), never
# the digits inside a model code ("ab12 gb" stays two tokens). A spaced "in" is only inches when
# no number follows it ("7 in 1" is a hub, not 7 inches).
_INCHES_RE = re.compile(
    r"(?<![a-z0-9.])(\d+(?:\.\d+)?)\s*"
    r"(?:\"|''|polegadas?\b|pol\b|inches\b|inch\b|in\b(?!\s*\d))"
)
# Whitespace is collapsed to single spaces first, so the unit and multiplier patterns need at most
# one space and cannot backtrack over long runs of blanks.
_UNIT_RE = re.compile(r"(?<![a-z0-9.])(\d+(?:\.\d+)?) " + _UNIT_SUFFIX)
_MULTIPLIER_RE = re.compile(r"(?<![a-z0-9.])(\d+) ?[x\u00d7] ?(?=\d)")
_LETTER_DOT_DIGIT_RE = re.compile(r"(?<=[a-z])\.(?=\d)")  # "m.2" -> "m2"
_NON_TOKEN_RE = re.compile(r"[^a-z0-9.]+")
_STRAY_DOT_RE = re.compile(r"(?<!\d)\.|\.(?!\d)")
_TOKEN_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789.")
_NATIVE_VALUE_RE = re.compile(r"[a-z0-9_]+:\S+")
# Trademark-like signs would otherwise decompose (NFKD) into letters glued to the word: "Core™"
# would become "coretm".
_MARKS = str.maketrans(dict.fromkeys("™®©℠℗", " "))
_INCH_MARKS = str.maketrans(dict.fromkeys("”“″〃", '"'))


def _fold(text: str) -> str:
    """Lowercase ASCII-ish text: diacritics stripped, compatibility forms and quotes unified."""
    # Quotes and primes become '"' before NFKD, which would split the double prime into two primes.
    unified = text.translate(_MARKS).translate(_INCH_MARKS)
    decomposed = unicodedata.normalize("NFKD", unified)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.casefold()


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


def title_signature(title: str) -> str:
    """Deterministic signature of a product title, insensitive to the order of its words.

    Diacritics, case, prices, discounts, promotional noise, and multi-letter function words are
    removed; model numbers, capacities, percentages, and single letters (``USB-A`` vs ``USB-C``,
    ``Galaxy A 55``) are kept as tokens. The result is the sorted list of tokens, repeats included,
    joined by spaces. Joins happen in the title's own word order, in a single pass: a unit only
    joins the number written right before it (``"27 polegadas"`` -> ``27in``).

    Raises:
        ProductKeyError: if ``title`` is not a string or has no identifying token left.
    """
    if not isinstance(title, str):
        raise ProductKeyError(f"Expected title string, got {type(title).__name__}.")
    text = " ".join(_fold(title).split())
    text = _CURRENCY_PREFIX_RE.sub(" ", text)
    text = _CURRENCY_SUFFIX_RE.sub(" ", text)
    text = _DISCOUNT_RE.sub(" ", text)
    text = _PERCENT_RE.sub(r" \1pct ", text)
    text = " ".join(_DECIMAL_COMMA_RE.sub(".", text).split())
    text = _INCHES_RE.sub(r"\1in ", text)
    text = _UNIT_RE.sub(r"\1\2", text)
    text = _MULTIPLIER_RE.sub(r"\1x", text)
    text = _LETTER_DOT_DIGIT_RE.sub("", text)
    text = _NON_TOKEN_RE.sub(" ", text)
    text = _STRAY_DOT_RE.sub(" ", text)
    tokens = [
        t for t in _drop_phrases(text.split()) if t not in NOISE_WORDS and t not in STOP_WORDS
    ]
    if not tokens:
        raise ProductKeyError(f"Title has no identifying tokens: {title!r}")
    return " ".join(sorted(tokens))


def _is_signature_token(token: str) -> bool:
    """Lowercase ASCII letters and digits, with dots only between two digits (``1.5tb``)."""
    if not token or not set(token) <= _TOKEN_CHARS:
        return False
    return all(
        0 < i < len(token) - 1 and token[i - 1].isdigit() and token[i + 1].isdigit()
        for i, ch in enumerate(token)
        if ch == "."
    )


def is_title_signature(value: str) -> bool:
    """Whether ``value`` has the shape ``title_signature`` produces: sorted lowercase tokens.

    Checked without a regular expression: a pattern for "tokens separated by spaces" with optional
    parts inside each token can backtrack exponentially on hostile input.
    """
    if not isinstance(value, str):
        return False
    tokens = value.split(" ")
    return all(_is_signature_token(t) for t in tokens) and tokens == sorted(tokens)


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
        if self.kind is ProductKeyKind.GTIN and normalize_gtin(self.value) != self.value:
            raise ProductKeyError(
                f"GTIN value must be a valid 14-digit GTIN; use normalize_gtin(): {self.value!r}"
            )
        if self.kind is ProductKeyKind.NATIVE and not _NATIVE_VALUE_RE.fullmatch(self.value):
            raise ProductKeyError(
                f"Native value must be 'retailer:native_id' without whitespace: {self.value!r}"
            )
        if self.kind is ProductKeyKind.TITLE and not is_title_signature(self.value):
            raise ProductKeyError(
                f"Title value must already be a signature; use title_signature(): {self.value!r}"
            )

    def __str__(self) -> str:
        return f"{self.kind}:{self.value}"


def resolve_product_key(
    *,
    url: CanonicalUrl | None = None,
    title: str | None = None,
    gtin: str | None = None,
    extra_keys: Iterable[ProductKey] = (),
) -> ProductKey:
    """Resolve the highest-precedence Product Key available for an Offer.

    ``gtin`` is a barcode as an official API returns it; an invalid or store-internal one is
    ignored. ``extra_keys`` is the seam for other layers, such as curated aliases.
    The title is only read when no other key exists, so a noisy post title never blocks an
    Offer that already has a native identifier. Among keys of the same precedence, the smallest
    value wins, so the result never depends on the order (or hashing) of ``extra_keys``.

    Raises:
        ProductKeyError: if no key can be resolved.
    """
    if url is not None and not isinstance(url, CanonicalUrl):
        raise ProductKeyError(f"url must be a CanonicalUrl or None, got {type(url).__name__}.")
    candidates = list(extra_keys)
    for key in candidates:
        if not isinstance(key, ProductKey):
            raise ProductKeyError(f"extra_keys must contain ProductKey values, got {key!r}.")
    if gtin is not None:
        if not isinstance(gtin, str):
            raise ProductKeyError(f"gtin must be a str or None, got {type(gtin).__name__}.")
        normalized = normalize_gtin(gtin)
        if normalized is not None:
            candidates.append(ProductKey(ProductKeyKind.GTIN, normalized))
    if url is not None and url.native_key is not None:
        candidates.append(ProductKey(ProductKeyKind.NATIVE, url.native_key))
    if not candidates and title is not None:
        candidates.append(ProductKey(ProductKeyKind.TITLE, title_signature(title)))
    if not candidates:
        raise ProductKeyError(
            "No valid GTIN, retailer native ID, or title available to resolve a Product Key."
        )
    best = max(k.kind.precedence for k in candidates)
    return min((k for k in candidates if k.kind.precedence == best), key=lambda k: k.value)
