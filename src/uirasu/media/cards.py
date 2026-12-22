"""The Offer Card: the official product image, the price, and the owner's brand (ADR 0049, 0056).

A card shows only facts already in the ``AlertMessage``: title, price, store, coupon, and the
recent median (the "common price") when the price is below it. The title shrinks and then may be
cut with an ellipsis; a price, coupon, store, or brand that does not fit is never cut, the card
is refused. The advertising notice lives in the channel description, not on the card (ADR 0097).

The look is the owner's visual identity (ADR 0100, ``docs/DESIGN-SYSTEM.md``).
"""

from __future__ import annotations

import io
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any

from uirasu.domain.money import MARKET_BR, Market, format_price
from uirasu.domain.routing import AlertKind
from uirasu.formatting.catalog import catalog_for, phrase
from uirasu.formatting.formatter import STORE_NAMES
from uirasu.media.images import ProductImage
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
_BOTTOM = 40
_COUPON_PADDING = (20, 8)
# role -> (Newsreader weight, italic)
_STYLES = {
    "brand": (600, False),
    "store": (400, True),
    "title": (500, False),
    "price": (700, False),
    "comparison": (400, False),
    "coupon": (600, False),
    "disclosure": (400, True),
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
    photo: Box
    texts: tuple[TextBox, ...]


def card_text(
    message: AlertMessage, *, affiliate: bool, market: Market = MARKET_BR
) -> CardText | None:
    """The card facts of ``message``, or ``None`` when it must not become a card.

    Only a Promotion without warnings gets one: Coupons, Perks, and Possible Price Bugs wait for
    the owner's visual identity (ADR 0066), and resale and watch alerts are personal. A card has
    no room for a warning, so a warned alert keeps the plain image. ``affiliate`` says whether
    the link published with the card is an Affiliate Link; the card carries no notice either way,
    because it lives in the channel description (ADR 0097).
    """
    del affiliate  # part of the contract; nothing on the card depends on it
    if message.kind is not AlertKind.PROMOTION or message.warnings:
        return None
    catalog = catalog_for(market.locale)
    facts = message.facts
    store = comparison = None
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
    return CardText(
        title=message.title,
        price=message.price,
        store=store,
        comparison=comparison,
        coupon=message.coupon,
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


def _font(role: str, size: int, sans: bool) -> Any:
    weight, italic = _STYLES[role]
    return _sans(size, weight >= 600) if sans else _serif(size, weight, italic)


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
    """A fact that must be drawn exactly: no character may be left out."""
    cleaned = _printable(text)
    if cleaned != " ".join(unicodedata.normalize("NFC", text).split()):
        raise CardError(f"the font cannot draw {text!r}")
    return cleaned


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
            cut = len(word) - 1
            while cut > 1 and not fits(word[:cut]):
                cut -= 1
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
    left, _, right, _ = _font(role, size, sans).getbbox(text)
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


Row = tuple[int, list[tuple[int, TextBox]]]  # the gap above, then (x offset, line) pairs


def _stack(content: CardText, width: int, wide: bool) -> list[Row]:
    """The text rows under (or beside) the photo."""
    rows: list[Row] = []
    if content.store is not None:
        rows.append((0, [(0, _fitted("store", content.store, (36 if wide else 32, 26), width))]))
    rows += [
        (4 if not index else 0, [(0, line)])
        for index, line in enumerate(_title(content.title, width, wide))
    ]
    price = _fitted("price", content.price, (168 if wide else 176, 64), width)
    rows.append((14, [(0, price)]))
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
        rows.append((18, [(0, comparison), (width - coupon.box[2], coupon)]))
    else:
        rows += [(18, [(0, line)]) for line in (comparison, coupon) if line is not None]
    if content.disclosure is not None:
        rows.append((24, [(0, _fitted("disclosure", content.disclosure, (28, 26), width))]))
    return rows


def _stack_height(rows: list[Row]) -> int:
    return sum(gap + max(line.box[3] for _, line in lines) for gap, lines in rows)


def _placed(rows: list[Row], left: int, top: int) -> list[TextBox]:
    boxes = []
    for gap, lines in rows:
        top += gap
        row_height = max(line.box[3] for _, line in lines)
        for offset, line in lines:
            _, _, width, height = line.box
            x, y = left + offset, top + (row_height - height) // 2
            box = (x, y, x + width, y + height)
            boxes.append(TextBox(line.role, line.text, box, line.size, line.bold, line.sans))
        top += row_height
    return boxes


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


def layout_card(content: CardText, style: CardStyle, card_format: CardFormat) -> Layout:
    """Where the photo plate and each line go.

    The header holds the logo and the brand text. Portrait formats stack the photo and the
    text; the landscape format puts the photo beside the text.

    Raises:
        CardError: when a fact cannot be drawn whole.
    """
    width, height = card_format.size
    margin, band = _MARGINS[card_format], _BANDS[card_format]
    harpy, wordmark = _lockup(band)
    room = width - 2 * margin - harpy.width - wordmark.width - 40
    brand = _fitted("brand", style.brand, (32, 24), room)
    right = width - margin + 8
    top = (band - brand.box[3]) // 2
    header = _placed([(0, [(right - brand.box[2] - margin, brand)])], margin, top)
    body_top = band + 37
    wide = width > height
    text_left = margin + _WIDE_PHOTO + _WIDE_GAP if wide else margin
    rows = _stack(content, width - margin - text_left, wide)
    stack_height = _stack_height(rows)
    bottom = height - _BOTTOM
    if wide:
        photo = (margin, body_top, margin + _WIDE_PHOTO, bottom)
        top = body_top + max(0, (bottom - body_top - stack_height) // 2)
    else:
        top = bottom - stack_height
        photo = (margin, body_top, width - margin, top - 44)
    if top + stack_height > bottom or photo[3] - photo[1] < height // 3:
        raise CardError("the text leaves no room for the photo")
    return Layout(photo, (*header, *_placed(rows, text_left, top)))


def _plate_color(picture: Any, panel: str) -> str | tuple[int, ...]:
    """The photo's own white when its edges are white, so no box shows around it."""
    width, height = picture.size
    xs, ys = (0, width // 2, width - 1), (0, height // 2, height - 1)
    edges = [picture.getpixel((x, y)) for x in xs for y in ys if x != xs[1] or y != ys[1]]
    if any(pixel[3] < 255 or min(pixel[:3]) < 250 for pixel in edges):
        return panel
    return tuple(sorted(pixel[band] for pixel in edges)[len(edges) // 2] for band in range(3))


def _draw_line(draw: Any, line: TextBox, style: CardStyle) -> None:
    left, top, right, bottom = line.box
    muted = line.role in {"store", "comparison", "disclosure"}
    color = _FEATHER if line.role == "brand" else style.muted if muted else style.ink
    if line.role == "price":
        for text, font, (x, y) in _price_shape(line.text, line.size, line.sans)[2]:
            draw.text((left + x, top + y), text, font=font, fill=color, anchor="ls")
        return
    font = _font(line.role, line.size, line.sans)
    if line.role == "coupon":
        draw.rectangle((left, top, right - 1, bottom - 1), outline=style.ink, width=_RULE)
        centre = ((left + right) / 2, (top + bottom) / 2)
        draw.text(centre, line.text, font=font, fill=color, anchor="mm")
        return
    draw.text((left, top), line.text, font=font, fill=color, anchor="la")


def render_card(
    photo: ProductImage, content: CardText, style: CardStyle, card_format: CardFormat
) -> bytes:
    """The card as a JPEG.

    Raises:
        CardError: when a fact cannot be drawn whole.
    """
    from PIL import Image, ImageDraw, ImageOps  # the optional ``cards`` extra

    layout = layout_card(content, style, card_format)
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
    with Image.open(io.BytesIO(photo.data)) as source:
        picture = ImageOps.exif_transpose(source).convert("RGBA")
    left, top, right, bottom = layout.photo
    plate = _plate_color(picture, style.panel)
    draw.rectangle((left, top, right - 1, bottom - 1), fill=plate, outline=style.ink, width=_RULE)
    if height > width:
        rule(bottom + 22)
    room = (
        min(right - left - 2 * _PHOTO_PADDING, _PHOTO_MAX_SCALE * picture.width),
        min(bottom - top - 2 * _PHOTO_PADDING, _PHOTO_MAX_SCALE * picture.height),
    )
    picture = ImageOps.contain(picture, room, Image.Resampling.LANCZOS)  # never cropped
    offset = ((left + right - picture.width) // 2, (top + bottom - picture.height) // 2)
    card.paste(picture, offset, picture)

    for line in layout.texts:
        _draw_line(draw, line, style)
    out = io.BytesIO()
    card.save(out, "JPEG", quality=92, subsampling=0)
    return out.getvalue()
