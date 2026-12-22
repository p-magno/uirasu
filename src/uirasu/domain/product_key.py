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
    "DIRECTION_WORDS",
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
    ("free", "shipping"),
    ("free", "delivery"),
)

# Words that point to a target: "HDMI para VGA" is not "VGA para HDMI". The next word as written
# (hyphenated parts included, as in "USB-A") gets the ``to`` prefix, so sorting keeps the sides;
# the words after it move freely ("Capa para iPhone 15 preta" is "Capa preta para iPhone 15").
DIRECTION_WORDS: frozenset[str] = frozenset({"para", "pra", "to"})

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
# ``\d`` also matches digits of other scripts, so the lookbehind refuses those too.
_NUMBER_START = r"(?<![a-z0-9.,])(?<!\d)"
_UNIT_SUFFIX = r"(tb|gb|mb|kb|ghz|mhz|hz|mah|wh|w|v|mm|cm|ms|ml|kg|g|l|fps|rpm)\b"
_CURRENCY_PREFIX = (
    r"(?P<sign>r\$|us\$|u\$|\$|€|£|\bbrl\b|\busd\b|\beur\b|\bgbp\b)\s*"
    # A capacity such as "USD 128GB" keeps its digits, even with a spaced unit, and "BRL 10%" is a
    # percentage, not ten reais.
    + r"(?!\d[\d.,]* ?"
    + _UNIT_SUFFIX
    + r"|\d[\d.,]*\s*%)(?P<amount>\d[\d.,]*)"
)
_CURRENCY_SUFFIX = (
    _NUMBER_START
    + r"(?P<number>\d[\d.,]*)\s*"
    + r"(?P<word>€|£|\breais\b|\beuros?\b|\bdollars?\b|\bbrl\b|\busd\b|\beur\b|\bgbp\b)"
)
# Prefixed amounts go first, as in "iPhone 15 BRL 4999", where "15 BRL" is not a price.
_CURRENCY_PREFIX_RE = re.compile(_CURRENCY_PREFIX)
_CURRENCY_SUFFIX_RE = re.compile(_CURRENCY_SUFFIX)
# "Off" joined by a hyphen is a name ("Off-White"), never a discount.
_DISCOUNT_WORD = (
    r"(?:off\b(?!-)|de\s+desconto\b|desconto\b|de\s+descuento\b|descuento\b|discount\b)"
)
# A money discount ("R$ 50 OFF", "50 reais de desconto") is noise as a whole, "off" included.
_MONEY_DISCOUNT_RE = re.compile(
    r"(?:" + _CURRENCY_PREFIX + r"|" + _CURRENCY_SUFFIX + r")\s*" + _DISCOUNT_WORD
)
# In a gift card title the first amount is the face value, which identifies the product ("Gift
# Card Steam R$ 50" is not the R$ 100 card); other amounts are the offer price and stay noise.
# "por R$ 45", "(por: R$ 45)" and "apenas R$ 45" are the offer price, even in a gift card title.
_PRICE_MARK_RE = re.compile(r"\b(?:por|for|apenas|somente)\s*[:-]?\s*$")
_GIFT_CARD_RE = re.compile(
    r"\bgift[ -]?cards?\b|\bvouchers?\b|\b(?:cartao|vale)(?: de)?[ -]presente\b"
)
_CURRENCY_CODES: dict[str, str] = {
    "r$": "brl",
    "reais": "brl",
    "brl": "brl",
    "us$": "usd",
    "u$": "usd",
    "$": "usd",
    "dollar": "usd",
    "dollars": "usd",
    "usd": "usd",
    "€": "eur",
    "euro": "eur",
    "euros": "eur",
    "eur": "eur",
    "£": "gbp",
    "gbp": "gbp",
}
# Only discounts are noise ("15% OFF", "-15%", "15% de desconto"); other percentages identify the
# product (a 65% keyboard is not a 75% keyboard, 70% chocolate is not 85%) and become "65pct".
# A minus sign is a discount only when it is glued to the number and starts a word ("-15%"); a
# spaced dash is a separator ("Keychron - 65%") and a dash between numbers is a range ("70%-85%").
_DISCOUNT_RE = re.compile(
    r"(?:(?<![^\s(\[])-" + _NUMBER_START + r"\d+(?:[.,]\d+)?\s*%(?:\s*" + _DISCOUNT_WORD + r")?)"
    r"|(?:" + _NUMBER_START + r"\d+(?:[.,]\d+)?\s*%\s*" + _DISCOUNT_WORD + r")"
)
_PERCENT_RE = re.compile(_NUMBER_START + r"(\d+(?:[.,]\d+)?)\s*%")
_DECIMAL_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")
# Units and multipliers only join a number that is a whole token ("12 gb" -> "12gb"), never
# the digits inside a model code ("ab12 gb" stays two tokens). A spaced "in" is only inches when
# no number follows it ("7 in 1" is a hub, not 7 inches).
_INCHES_RE = re.compile(
    r"(?<![a-z0-9.])(?<!\d)(\d+(?:\.\d+)?)\s*"
    r"(?:\"|''|polegadas?\b|pol\b|inches\b|inch\b|in\b(?!\s*\d))"
)
# Whitespace is collapsed to single spaces first, so the unit and multiplier patterns need at most
# one space and cannot backtrack over long runs of blanks.
_UNIT_RE = re.compile(r"(?<![a-z0-9.])(?<!\d)(\d+(?:\.\d+)?) " + _UNIT_SUFFIX)
_MULTIPLIER_RE = re.compile(r"(?<![a-z0-9.])(?<!\d)(\d+) ?[x\u00d7] ?(?=\d)")
_LETTER_DOT_DIGIT_RE = re.compile(r"(?<=[a-z])\.(?=\d)")  # "m.2" -> "m2"
_NON_TOKEN_RE = re.compile(r"[^a-z0-9.]+")
# Phrases end at punctuation or at a spaced dash or slash ("Adaptador HDMI para VGA - 1080p").
_PHRASE_BREAK_RE = re.compile(r"[,;|()\[\]{}]| [-\u2013\u2014/] ")
_STRAY_DOT_RE = re.compile(r"(?<!\d)\.|\.(?!\d)")
# What ends a run of letters and digits of any script inside a written word. A dot stays in the run:
# stray ones are already gone, and the others sit between digits ("1.5tb").
_PUNCTUATION_RE = re.compile(r"(?:[^\w.]|_)+")
# A token of a phrase: its text, the position of its written word, and whether it is a whole word.
_Token = tuple[str, int, bool]
_TOKEN_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789.")
_NATIVE_VALUE_RE = re.compile(r"[a-z0-9_]+:\S+")
# Trademark-like signs would otherwise decompose (NFKD) into letters glued to the word: "Core™"
# would become "coretm".
_MARKS = str.maketrans(dict.fromkeys("™®©℠℗", " "))
_INCH_MARKS = str.maketrans(dict.fromkeys("”“″〃", '"'))


def _fold(text: str) -> str:
    """Lowercase ASCII-ish text: diacritics stripped, compatibility forms and quotes unified.

    Decimal digits of any script become 0-9, so "16GB" written in Arabic-Indic digits is "16gb"
    and a gift card face value written in them keeps its value.
    """
    # Quotes and primes become '"' before NFKD, which would split the double prime into two primes.
    unified = text.translate(_MARKS).translate(_INCH_MARKS)
    decomposed = unicodedata.normalize("NFKD", unified)
    stripped = "".join(
        str(unicodedata.decimal(ch)) if ch.isdecimal() else ch
        for ch in decomposed
        if not unicodedata.combining(ch)
    )
    return stripped.casefold()


def _drop_phrases(tokens: list[_Token]) -> list[_Token]:
    """Drop the noise phrases; only whole words make a phrase, never pieces of longer words."""
    kept: list[_Token] = []
    i = 0
    while i < len(tokens):
        for phrase in NOISE_PHRASES:
            window = tokens[i : i + len(phrase)]
            if tuple(token for token, _, whole in window if whole) == phrase:
                i += len(phrase)
                break
        else:
            kept.append(tokens[i])
            i += 1
    return kept


def _amount_text(raw: str) -> str:
    """A written amount as plain digits: ``"1.000,00"`` -> ``1000``, ``"47,90"`` -> ``47.9``."""
    raw = raw.rstrip(".,")
    cut = max(raw.rfind(","), raw.rfind("."))
    whole, fraction = raw, ""
    if cut != -1 and len(raw) - cut - 1 in (1, 2):  # one or two digits after the mark: cents
        whole, fraction = raw[:cut], raw[cut + 1 :]
    digits = whole.replace(",", "").replace(".", "").lstrip("0") or "0"
    fraction = fraction.rstrip("0")
    return f"{digits}.{fraction}" if fraction else digits


def _face_value(match: re.Match[str]) -> str:
    """The token of a gift card face value: amount and currency code, as in ``50brl``."""
    groups = match.groupdict()
    sign = groups.get("sign") or groups["word"]
    amount = groups.get("amount") or groups["number"]
    return _amount_text(amount) + _CURRENCY_CODES[sign]


def _gift_card_face(text: str, amounts: list[re.Match[str]]) -> re.Match[str] | None:
    """The face value of a gift card title: its first amount not written as a price (``por``)."""
    if not _GIFT_CARD_RE.search(text):
        return None
    for match in sorted(amounts, key=lambda m: m.start()):
        # A bounded look back keeps this linear; "(somente: R$ 45)" still fits in it.
        if not _PRICE_MARK_RE.search(text[max(0, match.start() - 12) : match.start()]):
            return match
    return None


def _blank(match: re.Match[str]) -> str:
    return " " * len(match.group())


def _strip_money(text: str) -> str:
    """Remove prices and money discounts; a gift card keeps its face value as a token.

    Amounts are blanked rather than removed, so every match keeps its position in the text.
    """
    text = _MONEY_DISCOUNT_RE.sub(" ", text)
    prefixed = list(_CURRENCY_PREFIX_RE.finditer(text))
    blanked = _CURRENCY_PREFIX_RE.sub(_blank, text)
    suffixed = list(_CURRENCY_SUFFIX_RE.finditer(blanked))
    blanked = _CURRENCY_SUFFIX_RE.sub(_blank, blanked)
    face = _gift_card_face(text, prefixed + suffixed)
    if face is None:
        return blanked
    return f"{blanked[: face.start()]} {_face_value(face)} {blanked[face.end() :]}"


def _word_tokens(word: str) -> list[tuple[str, bool]]:
    """The tokens of one written word, each with whether it is a whole word.

    A letter the signature cannot read ("\u00de", "\u00d8", Cyrillic) is dropped, but it is still
    a letter: what it leaves of a word ("TO\u00de" -> "to") is a piece of a longer word, never a
    direction word or part of a noise phrase. Punctuation does separate words, so "to:" and
    "HDMI-to" still hold a whole "to".
    """
    tokens: list[tuple[str, bool]] = []
    for run in _PUNCTUATION_RE.split(_STRAY_DOT_RE.sub(" ", word)):
        pieces = _NON_TOKEN_RE.sub(" ", run).split()
        tokens.extend((piece, piece == run) for piece in pieces)
    return tokens


def _phrase_tokens(phrase: str) -> list[str]:
    """Identifying tokens of one phrase; the target of a direction word gets the ``to`` prefix.

    The target is the next word as written, so its hyphenated parts go with it (``USB-A``),
    while a letter after a space stays free (``para corrida M``).
    """
    words = [
        (token, position, whole)
        for position, word in enumerate(phrase.split())
        for token, whole in _word_tokens(word)
    ]
    tokens: list[str] = []
    target = False
    bound: int | None = None
    for token, position, whole in _drop_phrases(words):
        if whole and token in DIRECTION_WORDS:
            target = True
        elif token in NOISE_WORDS or token in STOP_WORDS:
            continue
        elif target or position == bound:
            tokens.append("to" + token)
            target, bound = False, position
        else:
            tokens.append(token)
    return tokens


def title_signature(title: str) -> str:
    """Deterministic signature of a product title, insensitive to the order of its words.

    Diacritics, case, prices, discounts, promotional noise, and multi-letter function words are
    removed; model numbers, capacities, percentages, and single letters (``USB-A`` vs ``USB-C``,
    ``Galaxy A 55``) are kept as tokens. The result is the sorted list of tokens, repeats included,
    joined by spaces. Joins happen in the title's own word order, in a single pass: a unit only
    joins the number written right before it (``"27 polegadas"`` -> ``27in``).

    Three things keep distinct products apart (issue #241): a gift card keeps its face value
    (``"Gift Card Steam R$ 50"`` -> ``50brl``), while an amount after ``por`` and later amounts
    are the offer price; ``off`` and ``free`` are noise only inside a discount or shipping phrase
    (``Off-White``, ``Free Run`` are names); and a direction word (``para``, ``pra``, ``to``)
    prefixes its target, the next word as written (``USB-A`` included), with ``to``, so
    ``"HDMI para VGA"`` and ``"VGA para HDMI"`` differ. Every other word moves freely.

    Raises:
        ProductKeyError: if ``title`` is not a string or has no identifying token left.
    """
    if not isinstance(title, str):
        raise ProductKeyError(f"Expected title string, got {type(title).__name__}.")
    text = " ".join(_fold(title).split())
    text = _strip_money(text)
    text = _DISCOUNT_RE.sub(" ", text)
    text = _PERCENT_RE.sub(r" \1pct ", text)
    text = " ".join(_DECIMAL_COMMA_RE.sub(".", text).split())
    text = _INCHES_RE.sub(r"\1in ", text)
    text = _UNIT_RE.sub(r"\1\2", text)
    text = _MULTIPLIER_RE.sub(r"\1x", text)
    text = _LETTER_DOT_DIGIT_RE.sub("", text)
    tokens = [t for phrase in _PHRASE_BREAK_RE.split(text) for t in _phrase_tokens(phrase)]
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
    Offer that already has a native identifier. A retailer id outside the native key format
    (``loja-x``) is not a native key, so the Offer falls back to the title instead of failing.
    Among keys of the same precedence, the smallest value wins, so the result never depends on
    the order (or hashing) of ``extra_keys``.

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
    native = url.native_key if url is not None else None
    if native is not None and _NATIVE_VALUE_RE.fullmatch(native):
        candidates.append(ProductKey(ProductKeyKind.NATIVE, native))
    if not candidates and title is not None:
        candidates.append(ProductKey(ProductKeyKind.TITLE, title_signature(title)))
    if not candidates:
        raise ProductKeyError(
            "No valid GTIN, retailer native ID, or title available to resolve a Product Key."
        )
    best = max(k.kind.precedence for k in candidates)
    return min((k for k in candidates if k.kind.precedence == best), key=lambda k: k.value)
