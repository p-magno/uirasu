"""The cards of an alert: an offer, with or without its photo, and a coupon (ADR 0049, 0056).

A card shows only facts already in the ``AlertMessage``: title, price, store, coupon, niche, the
recent median (the "common price") and how far below it the price is, and a coupon's conditions.
The title shrinks and then may be cut with an ellipsis; a price, code, store, or brand that does
not fit is never cut, the card is refused. The advertising notice lives in the channel
description, not on the card (ADR 0097).

The look is the owner's visual identity (ADR 0100, ``docs/DESIGN-SYSTEM.md``).
"""

from __future__ import annotations

import io
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any

from uirasu.domain.anomaly import drop_percent
from uirasu.domain.money import MARKET_BR, Market, format_price
from uirasu.domain.routing import AlertKind
from uirasu.formatting.catalog import CARD_SECTIONS, catalog_for, phrase
from uirasu.formatting.formatter import STORE_NAMES, percent_text
from uirasu.media.images import DECODERS, ProductImage
from uirasu.ports.publisher import AlertMessage

__all__ = [
    "CardError",
    "CardFormat",
    "CardStyle",
    "CardText",
    "card_text",
    "layout_card",
    "render_card",
]

_FONTS = Path(__file__).parent / "fonts"
_BRAND = Path(__file__).parent / "brand"
_ELLIPSIS = "…"
_GRAPHITE = "#0D1718"  # the harpy's own ground: the logo is only ever placed on it
_FEATHER = "#CBD4DF"
_RULE = 2
_PHOTO_PADDING = 18
_PHOTO_MAX_SCALE = 2  # a small picture blown up further turns into a blur
_WIDE_PHOTO = 700
_WIDE_GAP = 56
_FOOT = 72  # from the bottom edge up to the rule above the brand
_FOOT_GAP = 22  # between the content and that rule
_DISCOUNT_GAP = (28, 26)  # price to rule, rule to percentage
_SMALLEST_DROP = Decimal("0.05")  # anything lower reads "0,0%"
_COUPON_PADDING = (20, 8)
_INSET = 56  # inside the plate of a card without a photo
_COUPON_COLUMN = 560  # the landscape coupon card: title and discount on the left
_CODE_PADDING = (24, 60, 16)  # least and most on the sides, and above and below the code
_CODE_RULE = 5
_TRACKING = {"section": 0.14, "code": 0.08}  # letter spacing, as a share of the size
# role -> (Newsreader weight, italic); the coupon code is set in Archivo instead
_STYLES = {
    "brand": (400, True),
    "store": (400, True),
    "title": (500, False),
    "price": (700, False),
    "comparison": (400, False),
    "coupon": (600, False),
    "disclosure": (400, True),
    "section": (600, False),
    "discount": (700, False),
    "discount_label": (400, True),
    "opening": (500, True),
    "heading": (500, True),
    "off": (700, False),
    "detail": (400, False),
    "code": (800, False),
}
_DROPPED = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Mn"})

Box = tuple[int, int, int, int]


class CardError(Exception):
    """The facts cannot be drawn whole on this card."""


class CardFormat(Enum):
    """The image size for each Buffer channel (ADR 0050), in pixels."""

    THREADS = (1080, 1350)
    PINTEREST = (1000, 1500)
    X = (1600, 900)

    @property
    def size(self) -> tuple[int, int]:
        return self.value


@dataclass(frozen=True, slots=True)
class CardStyle:
    """The brand text and the colors of a card; the brand has no default."""

    brand: str
    background: str = "#F5F0E6"
    panel: str = "#FFFDF8"
    ink: str = "#1D1B17"
    muted: str = "#575044"
    highlight: str = "#0A6B4A"

    def __post_init__(self) -> None:
        if not self.brand.strip():
            raise ValueError("brand must not be empty.")


@dataclass(frozen=True, slots=True)
class CardText:
    """The facts a card draws."""

    title: str
    price: str
    store: str | None = None
    comparison: str | None = None
    coupon: str | None = None
    disclosure: str | None = None
    discount: str | None = None  # "25,0%": how far the price is below the common price
    discount_label: str | None = None
    section: str | None = None
    date: str | None = None
    details: tuple[str, ...] = ()  # a coupon's conditions
    is_coupon: bool = False  # the price is what the coupon takes off; there is no photo


@dataclass(frozen=True, slots=True)
class TextBox:
    role: str
    text: str
    box: Box
    size: int
    bold: bool
    sans: bool = False  # drawn with the fallback font: the serif lacks a character


@dataclass(frozen=True, slots=True)
class Layout:
    photo: Box | None  # the plate of the photo, when the card has one
    texts: tuple[TextBox, ...]
    frame: Box | None = None  # otherwise, the plate the text is set in


def card_text(
    message: AlertMessage,
    *,
    affiliate: bool,
    market: Market = MARKET_BR,
    on: date | None = None,
) -> CardText | None:
    """The card facts of ``message``, or ``None`` when it must not become a card.

    Promotions and Coupons without warnings get one: Perks and Possible Price Bugs wait for a
    design, and resale and watch alerts are personal. A card has no room for a warning, so a
    warned alert keeps what it had: an ended offer or coupon and a seller below the minimum
    count as warned. ``on`` is the day the card is dated; without it there is no date.
    ``affiliate`` says whether the link published with the card is an Affiliate Link; the card
    carries no notice either way, because it lives in the channel description (ADR 0097).
    """
    del affiliate  # part of the contract; nothing on the card depends on it
    if message.warnings:
        return None
    catalog = catalog_for(market.locale)
    # The formatter writes these two outside ``warnings``.
    if phrase(catalog, "ended") in message.details:
        return None
    if message.seller == phrase(catalog, "seller_caution"):
        return None
    day = None
    if on is not None:
        month = phrase(catalog, f"month_{on.month}")
        day = phrase(catalog, "card_date", day=str(on.day), month=month)
    if message.kind is AlertKind.COUPON:
        if message.coupon is None:
            return None
        return CardText(
            title=message.title,
            price=message.price,
            coupon=message.coupon.removeprefix(phrase(catalog, "coupon", coupon="")),
            section=phrase(catalog, "card_coupons"),
            date=day,
            details=message.details,
            is_coupon=True,
        )
    if message.kind is not AlertKind.PROMOTION:
        return None
    facts = message.facts
    store = comparison = discount = label = None
    if facts is not None:
        store = STORE_NAMES.get(facts.store or "")
        price, median = facts.price, facts.median_price
        if (
            price is not None
            and median is not None
            and median.currency == price.currency == market.currency
            and median.amount > price.amount
        ):
            comparison = phrase(catalog, "card_median", median=format_price(median, market))
            drop = drop_percent(median.amount, price.amount)
            if drop >= _SMALLEST_DROP:
                percent = percent_text(catalog, drop)
                discount = phrase(catalog, "card_discount", percent=percent)
                label = phrase(catalog, "card_below_common")
    tag = (message.niche or "").removeprefix("#")
    return CardText(
        title=message.title,
        price=message.price,
        store=store,
        comparison=comparison,
        coupon=message.coupon,
        discount=discount,
        discount_label=label,
        section=CARD_SECTIONS.get(market.locale, {}).get(tag),
        date=day,
    )


_MARGINS = {CardFormat.THREADS: 60, CardFormat.PINTEREST: 60, CardFormat.X: 72}
_BANDS = {CardFormat.THREADS: 150, CardFormat.PINTEREST: 160, CardFormat.X: 128}


@lru_cache(maxsize=256)
def _serif(size: int, weight: int, italic: bool) -> Any:
    from PIL import ImageFont  # the optional ``cards`` extra

    name = "Newsreader-Italic.ttf" if italic else "Newsreader.ttf"
    # The basic layout engine gives the same pixels with or without libraqm installed.
    font = ImageFont.truetype(str(_FONTS / name), size, layout_engine=ImageFont.Layout.BASIC)
    font.set_variation_by_axes([weight, min(72, max(6, size))])  # weight, optical size
    return font


@lru_cache(maxsize=64)
def _sans(size: int, bold: bool) -> Any:
    from PIL import ImageFont

    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(str(_FONTS / name), size, layout_engine=ImageFont.Layout.BASIC)


@lru_cache(maxsize=64)
def _grotesque(size: int, weight: int) -> Any:
    from PIL import ImageFont

    path = str(_FONTS / "Archivo.ttf")
    font = ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)
    font.set_variation_by_axes([weight, 100])  # weight, width
    return font


def _font(role: str, size: int, sans: bool) -> Any:
    weight, italic = _STYLES[role]
    if sans:
        return _sans(size, weight >= 600)
    return _grotesque(size, weight) if role == "code" else _serif(size, weight, italic)


def _shown(role: str, text: str) -> str:
    """The section and date are set in capitals, standing in for small capitals."""
    return text.upper() if role == "section" else text


@lru_cache(maxsize=4096)
def _has_glyph(char: str, serif: bool = False) -> bool:
    font = _serif(32, 400, False) if serif else _sans(32, False)

    def shape(text: str) -> tuple[tuple[int, int], bytes]:
        mask = font.getmask(text)
        return mask.size, bytes(mask)

    return shape(char) != shape("\U0010fffd")  # the "missing glyph" box


def _needs_sans(text: str) -> bool:
    return not all(char.isspace() or _has_glyph(char, serif=True) for char in text)


def _printable(text: str) -> str:
    """``text`` without what the fonts cannot draw (emoji, controls, other scripts)."""
    words = unicodedata.normalize("NFC", text).split()
    cleaned = (
        "".join(c for c in word if unicodedata.category(c) not in _DROPPED and _has_glyph(c))
        for word in words
    )
    return " ".join(word for word in cleaned if word)


def _whole(text: str) -> str:
    """A fact that must be drawn exactly: not empty, and no character may be left out."""
    cleaned = _printable(text)
    if not cleaned or cleaned != " ".join(unicodedata.normalize("NFC", text).split()):
        raise CardError(f"the font cannot draw {text!r}")
    return cleaned


def _longest_fitting(word: str, fits: Callable[[str], bool]) -> int:
    """How many letters of a word too long for a line go on it (at least one).

    A longer prefix is never narrower, so a binary search finds the cut.
    """
    low, high = 1, len(word) - 1
    while low < high:
        middle = (low + high + 1) // 2
        if fits(word[:middle]):
            low = middle
        else:
            high = middle - 1
    return low


def _wrap(text: str, fits: Callable[[str], bool], limit: int) -> tuple[list[str], bool]:
    """Greedy word wrap into at most ``limit`` lines, breaking words that are too long.

    The flag says the text did not fit and the last line was cut with an ellipsis.
    """
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}" if line else word
        if fits(candidate):
            line = candidate
            continue
        if line:
            lines.append(line)
        while not fits(word):
            cut = _longest_fitting(word, fits)
            lines.append(word[:cut])
            word = word[cut:]
        line = word
    lines.append(line)
    if len(lines) <= limit:
        return lines, False
    last = lines[limit - 1]
    while last and not fits(last.rstrip() + _ELLIPSIS):
        last = last[:-1]
    return [*lines[: limit - 1], last.rstrip() + _ELLIPSIS], True


def _width(role: str, text: str, size: int, sans: bool) -> int:
    font = _font(role, size, sans)
    text = _shown(role, text)
    if role in _TRACKING:
        spacing = round(size * _TRACKING[role])
        return round(sum(font.getlength(char) for char in text) + spacing * (len(text) - 1))
    left, _, right, _ = font.getbbox(text)
    return int(right - min(left, 0))


def _height(role: str, size: int, sans: bool) -> int:
    return sum(_font(role, size, sans).getmetrics())


def _price_parts(text: str) -> tuple[str, str]:
    """The currency symbol and the number of "R$ 149,90"; no symbol in other shapes."""
    symbol, _, number = text.partition(" ")
    if number and not any(char.isdigit() for char in symbol):
        return symbol, number
    return "", text


def _price_shape(text: str, size: int, sans: bool) -> tuple[int, int, list[tuple[str, Any, Any]]]:
    """Width, height, and the (text, font, baseline origin) pieces of a price.

    The currency symbol is small and raised to the top of the digits.
    """
    symbol, number = _price_parts(text)
    big = _font("price", size, sans)
    _, top, right, bottom = big.getbbox(number, anchor="ls")
    baseline = -top
    pieces = []
    start = 0
    if symbol:
        small = _font("price", round(size * 0.4), sans)
        raised = small.getbbox("0", anchor="ls")[1] - big.getbbox("0", anchor="ls")[1]
        pieces.append((symbol, small, (0, baseline - raised)))
        start = int(small.getbbox(symbol, anchor="ls")[2]) + round(size * 0.07)
    pieces.append((number, big, (start, baseline)))
    return start + int(right), int(bottom - top), pieces


def _fitted(role: str, text: str, sizes: tuple[int, int], width: int) -> TextBox:
    """One whole line, shrunk from ``sizes[0]`` down to ``sizes[1]`` until it fits."""
    text = _whole(text)
    sans = _needs_sans(text)
    for size in range(sizes[0], sizes[1] - 1, -2):
        if role == "price":
            measured, height, _ = _price_shape(text, size, sans)
        else:
            measured, height = _width(role, text, size, sans), _height(role, size, sans)
        if role == "coupon":
            measured, height = measured + 2 * _COUPON_PADDING[0], height + 2 * _COUPON_PADDING[1]
        if measured <= width:
            bold = _STYLES[role][0] >= 600
            return TextBox(role, text, (0, 0, measured, height), size, bold, sans)
    raise CardError(f"the {role} does not fit on the card")


def _title(text: str, width: int, wide: bool) -> list[TextBox]:
    """The title at the largest size that holds it whole, or cut at the smallest size."""
    title = _printable(text)
    if not title:
        raise CardError("the title has nothing the font can draw")
    sans = _needs_sans(title)
    largest, smallest, limit = (58, 38, 4) if wide else (54, 40, 3)
    for size in range(largest, smallest - 1, -2):
        lines, cut = _wrap(title, lambda t, s=size: _width("title", t, s, sans) <= width, limit)
        if not cut:
            break
    return [
        TextBox(
            "title",
            line,
            (0, 0, _width("title", line, size, sans), _height("title", size, sans)),
            size,
            False,
            sans,
        )
        for line in lines
    ]


Item = tuple[int, int, TextBox]  # x and y inside the row, and the line
Row = tuple[int, list[Item]]  # the gap above, then what sits side by side


def _row(*lines: tuple[int, TextBox]) -> list[Item]:
    """One row of (x, line) pairs, each centered on the tallest."""
    height = max(line.box[3] for _, line in lines)
    return [(x, (height - line.box[3]) // 2, line) for x, line in lines]


def _sized(role: str, text: str, size: int, width: int, height: int) -> TextBox:
    bold = _STYLES[role][0] >= 600
    return TextBox(role, text, (0, 0, width, height), size, bold, _needs_sans(text))


def _discount(number: str, label: str | None, wide: bool) -> tuple[int, int, list[Item]]:
    """The percentage over its two-line label: width, height, and the lines inside."""
    number = _whole(number)
    size, small = (80, 30) if wide else (74, 28)
    _, top, right, bottom = _font("discount", size, _needs_sans(number)).getbbox(
        number, anchor="ls"
    )
    items = [(0, 0, _sized("discount", number, size, int(right), int(bottom - top)))]
    y = int(bottom - top) + 10
    pitch = round(small * 1.15)
    for text in (label or "").split("\n"):
        if text:
            line = _whole(text)
            width = _width("discount_label", line, small, _needs_sans(line))
            items.append((0, y, _sized("discount_label", line, small, width, pitch)))
            y += pitch
    return max(line.box[2] for _, _, line in items), y, items


def _price_row(content: CardText, width: int, wide: bool) -> list[Item]:
    """The price, with the percentage below the common price beside it."""
    sizes = (168 if wide else 176, 64)
    if content.discount is None:
        return _row((0, _fitted("price", content.price, sizes, width)))
    block_width, block_height, block = _discount(content.discount, content.discount_label, wide)
    gap = sum(_DISCOUNT_GAP)
    # beside the percentage the price may shrink further: it is never cut or left out
    price = _fitted("price", content.price, (sizes[0], 48), width - gap - block_width)
    height = max(price.box[3], block_height)
    left, top = price.box[2] + gap, (height - block_height) // 2
    return [
        (0, (height - price.box[3]) // 2, price),
        *((left + x, top + y, line) for x, y, line in block),
    ]


def _stack(content: CardText, width: int, wide: bool) -> list[Row]:
    """The text rows under (or beside) the photo."""
    rows: list[Row] = []
    if content.store is not None:
        store = _fitted("store", content.store, (36 if wide else 32, 26), width)
        rows.append((0, _row((0, store))))
    rows += [
        (4 if not index else 0, _row((0, line)))
        for index, line in enumerate(_title(content.title, width, wide))
    ]
    rows.append((14, _price_row(content, width, wide)))
    comparison = coupon = None
    if content.comparison is not None:
        comparison = _fitted("comparison", content.comparison, (34, 28), width)
    if content.coupon is not None:
        coupon = _fitted("coupon", content.coupon, (30, 24), width)
    if (
        not wide
        and comparison is not None
        and coupon is not None
        and comparison.box[2] + 20 + coupon.box[2] <= width
    ):
        rows.append((18, _row((0, comparison), (width - coupon.box[2], coupon))))
    else:
        rows += [(18, _row((0, line))) for line in (comparison, coupon) if line is not None]
    if content.disclosure is not None:
        disclosure = _fitted("disclosure", content.disclosure, (28, 26), width)
        rows.append((24, _row((0, disclosure))))
    return rows


def _extent(items: list[Item]) -> int:
    return max(y + line.box[3] for _, y, line in items)


def _stack_height(rows: list[Row]) -> int:
    return sum(gap + _extent(items) for gap, items in rows)


def _at(line: TextBox, x: int, y: int) -> TextBox:
    _, _, width, height = line.box
    box = (x, y, x + width, y + height)
    return TextBox(line.role, line.text, box, line.size, line.bold, line.sans)


def _placed(rows: list[Row], left: int, top: int) -> list[TextBox]:
    boxes = []
    for gap, items in rows:
        top += gap
        boxes += [_at(line, left + x, top + y) for x, y, line in items]
        top += _extent(items)
    return boxes


def _header(content: CardText, card_format: CardFormat) -> list[TextBox]:
    """The section and date, right-aligned: one line, or two when the logo leaves no room."""
    parts = [part for part in (content.section, content.date) if part]
    if not parts:
        return []
    width = card_format.size[0]
    margin, band = _MARGINS[card_format], _BANDS[card_format]
    harpy, wordmark = _lockup(band)
    right = width - margin + 8
    room = right - (margin - 8 + harpy.width + 14 + wordmark.width) - 24
    size = 24 if card_format is CardFormat.X else 22
    try:
        lines = [_fitted("section", " · ".join(parts), (size, size - 4), room)]
    except CardError:
        lines = [_fitted("section", part, (size, 14), room) for part in parts]
    top = (band - sum(line.box[3] for line in lines)) // 2
    placed = []
    for line in lines:
        placed.append(_at(line, right - line.box[2], top))
        top += line.box[3]
    return placed


def _footer(style: CardStyle, card_format: CardFormat) -> TextBox:
    """The brand text, under the foot rule on the right."""
    width, height = card_format.size
    margin = _MARGINS[card_format]
    size = 30 if card_format is CardFormat.X else 28
    brand = _fitted("brand", style.brand, (size, 22), width - 2 * margin)
    top = height - _FOOT + _RULE + (_FOOT - _RULE - brand.box[3]) // 2
    return _at(brand, width - margin - brand.box[2], top)


def _opening(content: CardText, style: CardStyle, frame: Box, wide: bool) -> TextBox:
    """The large word on the plate when there is no photo: the section, store, or brand."""
    word = content.section or content.store or style.brand
    left, top, right, bottom = frame
    sizes = (150 if wide else 210, 40)
    line = _fitted("opening", word, sizes, right - left - 2 * _INSET)
    return _at(line, (left + right - line.box[2]) // 2, (top + bottom - line.box[3]) // 2)


def _code(text: str, width: int, wide: bool) -> TextBox:
    least, most, padding = _CODE_PADDING
    line = _fitted("code", text, (96 if wide else 104, 18), width - 2 * least)
    box_width = min(width, line.box[2] + 2 * most)
    height = line.box[3] + 2 * padding
    return TextBox("code", line.text, (0, 0, box_width, height), line.size, True, line.sans)


def _column(lines: list[tuple[int, TextBox]], left: int, right: int, frame: Box) -> list[TextBox]:
    """(gap, line) pairs centered both ways between ``left`` and ``right`` in ``frame``."""
    height = sum(gap + line.box[3] for gap, line in lines)
    if height > frame[3] - frame[1] - 48:
        raise CardError("the coupon does not fit on the card")
    top = (frame[1] + frame[3] - height) // 2
    placed = []
    for gap, line in lines:
        top += gap
        placed.append(_at(line, (left + right - line.box[2]) // 2, top))
        top += line.box[3]
    return placed


def _coupon_lines(content: CardText, frame: Box, wide: bool) -> list[TextBox]:
    """A coupon card: what it takes off, its conditions, and the code between two rules."""
    if content.coupon is None:
        raise CardError("a coupon card needs a code")
    left, _, right, _ = frame
    split = left + _COUPON_COLUMN if wide else right
    first = split - left - 2 * _INSET
    second = right - split - 2 * _INSET if wide else first
    head = [
        (0, _fitted("heading", content.title, (60 if wide else 64, 36), first)),
        (20, _fitted("off", content.price, (180 if wide else 210, 40), first)),
    ]
    facts = []
    for index, text in enumerate(content.details):
        line = _fitted("detail", text, (40 if wide else 42, 26), second)
        facts.append((round(line.size * 0.3) if index else 52, line))
    code = [(46 if wide else 52, _code(content.coupon, second, wide))]
    if wide:
        return [
            *_column(head, left, split, frame),
            *_column(facts + code, split, right, frame),
        ]
    return _column(head + facts + code, left, right, frame)


@lru_cache(maxsize=16)
def _logo(name: str, height: int) -> Any:
    """A logo file at ``height`` pixels, in its own proportions and colors."""
    from PIL import Image

    with Image.open(_BRAND / name) as source:
        picture = source.convert("RGBA")
    width = round(picture.width * height / picture.height)
    return picture.resize((width, height), Image.Resampling.LANCZOS)


def _lockup(band: int) -> tuple[Any, Any]:
    return _logo("harpy.png", round(band * 0.78)), _logo("wordmark.png", round(band * 0.5))


def layout_card(
    content: CardText, style: CardStyle, card_format: CardFormat, *, photo: bool = True
) -> Layout:
    """Where the plate and each line go.

    The header holds the logo, the section, and the date; the foot holds the brand text.
    Portrait formats stack the plate and the text; the landscape format puts the plate beside
    the text. Without ``photo`` the plate shows one large word, and a coupon card is one plate
    with everything in it.

    Raises:
        CardError: when a fact cannot be drawn whole.
    """
    width, height = card_format.size
    margin, band = _MARGINS[card_format], _BANDS[card_format]
    signed = [*_header(content, card_format), _footer(style, card_format)]
    body_top = band + 37
    bottom = height - _FOOT - _FOOT_GAP
    wide = width > height
    if content.is_coupon:
        frame = (margin, body_top, width - margin, bottom)
        return Layout(None, (*signed, *_coupon_lines(content, frame, wide)), frame)
    text_left = margin + _WIDE_PHOTO + _WIDE_GAP if wide else margin
    rows = _stack(content, width - margin - text_left, wide)
    stack_height = _stack_height(rows)
    if wide:
        plate = (margin, body_top, margin + _WIDE_PHOTO, bottom)
        top = body_top + max(0, (bottom - body_top - stack_height) // 2)
    else:
        top = bottom - stack_height
        plate = (margin, body_top, width - margin, top - 44)
    if top + stack_height > bottom or plate[3] - plate[1] < height // 3:
        raise CardError("the text leaves no room for the photo")
    texts = (*signed, *_placed(rows, text_left, top))
    if photo:
        return Layout(plate, texts)
    return Layout(None, (*texts, _opening(content, style, plate, wide)), plate)


def _plate_color(picture: Any, panel: str) -> str | tuple[int, ...]:
    """The photo's own white when its edges are white, so no box shows around it."""
    width, height = picture.size
    xs, ys = (0, width // 2, width - 1), (0, height // 2, height - 1)
    edges = [picture.getpixel((x, y)) for x in xs for y in ys if x != xs[1] or y != ys[1]]
    if not edges or any(pixel[3] < 255 or min(pixel[:3]) < 250 for pixel in edges):
        return panel
    return tuple(sorted(pixel[band] for pixel in edges)[len(edges) // 2] for band in range(3))


def _draw_tracked(draw: Any, line: TextBox, color: str, start: float) -> None:
    font = _font(line.role, line.size, line.sans)
    spacing = round(line.size * _TRACKING[line.role])
    middle = (line.box[1] + line.box[3]) / 2
    for char in _shown(line.role, line.text):
        draw.text((start, middle), char, font=font, fill=color, anchor="lm")
        start += font.getlength(char) + spacing


def _draw_line(draw: Any, line: TextBox, style: CardStyle) -> None:
    left, top, right, bottom = line.box
    color = style.ink
    if line.role in {"store", "comparison", "disclosure", "detail"}:
        color = style.muted
    elif line.role in {"discount", "discount_label", "opening", "off"}:
        color = style.highlight
    if line.role == "price":
        for text, font, (x, y) in _price_shape(line.text, line.size, line.sans)[2]:
            draw.text((left + x, top + y), text, font=font, fill=color, anchor="ls")
        return
    if line.role == "section":
        _draw_tracked(draw, line, _FEATHER, left)
        return
    if line.role == "code":
        for y in (top, bottom - _CODE_RULE):
            draw.rectangle((left, y, right - 1, y + _CODE_RULE - 1), fill=color)
        used = _width("code", line.text, line.size, line.sans)
        _draw_tracked(draw, line, color, (left + right - used) / 2)
        return
    font = _font(line.role, line.size, line.sans)
    if line.role == "discount":
        ascent = font.getbbox(line.text, anchor="ls")[1]
        draw.text((left, top - ascent), line.text, font=font, fill=color, anchor="ls")
        return
    if line.role in {"coupon", "opening", "off", "heading", "detail", "discount_label"}:
        if line.role == "coupon":
            draw.rectangle((left, top, right - 1, bottom - 1), outline=style.ink, width=_RULE)
        centre = ((left + right) / 2, (top + bottom) / 2)
        if line.role == "discount_label":
            draw.text((left, centre[1]), line.text, font=font, fill=color, anchor="lm")
        else:
            draw.text(centre, line.text, font=font, fill=color, anchor="mm")
        return
    draw.text((left, top), line.text, font=font, fill=color, anchor="la")


def _draw_photo(card: Any, draw: Any, photo: ProductImage, plate: Box, style: CardStyle) -> None:
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(photo.data), formats=DECODERS) as source:
        picture = ImageOps.exif_transpose(source).convert("RGBA")
    left, top, right, bottom = plate
    fill = _plate_color(picture, style.panel)
    draw.rectangle((left, top, right - 1, bottom - 1), fill=fill, outline=style.ink, width=_RULE)
    room = (
        min(right - left - 2 * _PHOTO_PADDING, _PHOTO_MAX_SCALE * picture.width),
        min(bottom - top - 2 * _PHOTO_PADDING, _PHOTO_MAX_SCALE * picture.height),
    )
    picture = ImageOps.contain(picture, room, Image.Resampling.LANCZOS)  # never cropped
    offset = ((left + right - picture.width) // 2, (top + bottom - picture.height) // 2)
    card.paste(picture, offset, picture)


def render_card(
    photo: ProductImage | None, content: CardText, style: CardStyle, card_format: CardFormat
) -> bytes:
    """The card as a JPEG; a coupon card never takes a photo.

    Raises:
        CardError: when a fact cannot be drawn whole.
    """
    from PIL import Image, ImageDraw  # the optional ``cards`` extra

    layout = layout_card(content, style, card_format, photo=photo is not None)
    width, height = card_format.size
    margin, band = _MARGINS[card_format], _BANDS[card_format]
    card = Image.new("RGB", card_format.size, style.background)
    draw = ImageDraw.Draw(card)

    draw.rectangle((0, 0, width - 1, band - 1), fill=_GRAPHITE)
    harpy, wordmark = _lockup(band)
    card.paste(harpy, (margin - 8, (band - harpy.height) // 2), harpy)
    card.paste(wordmark, (margin - 8 + harpy.width + 14, (band - wordmark.height) // 2), wordmark)

    def rule(y: int) -> None:
        draw.rectangle((margin, y, width - margin - 1, y + _RULE - 1), fill=style.ink)

    rule(band + 9)
    rule(height - _FOOT)
    plate = layout.frame
    if layout.photo is not None and photo is not None:
        plate = layout.photo
        _draw_photo(card, draw, photo, plate, style)
    elif plate is not None:
        left, top, right, bottom = plate
        box = (left, top, right - 1, bottom - 1)
        draw.rectangle(box, fill=style.panel, outline=style.ink, width=_RULE)
        if content.is_coupon and width > height:
            x = left + _COUPON_COLUMN
            draw.rectangle((x, top + 60, x + _RULE - 1, bottom - 60), fill=style.ink)
    if plate is not None and height > width and not content.is_coupon:
        rule(plate[3] + 22)

    for line in layout.texts:
        _draw_line(draw, line, style)
    block = [line.box for line in layout.texts if line.role.startswith("discount")]
    if block:  # a thin rule between the price and the percentage, as tall as both
        x = block[0][0] - _DISCOUNT_GAP[1]
        foot = max(box[3] for box in block)
        draw.rectangle((x, block[0][1], x + _RULE - 1, foot - 1), fill=style.ink)
    out = io.BytesIO()
    card.save(out, "JPEG", quality=92, subsampling=0)
    return out.getvalue()
