"""The Offer Card: the official product image, the price, and the owner's brand (ADR 0049, 0056).

A card shows only facts already in the ``AlertMessage``: title, price, store, coupon, the recent
median when the price is below it, and the affiliate disclosure. The title may be cut with an
ellipsis; a price, coupon, store, or brand that does not fit is never cut, the card is refused.

The colors and the font are neutral placeholders until the owner defines the visual identity
(``docs/DESIGN-SYSTEM.md``).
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
_ELLIPSIS = "…"
_MARGIN = 64
_PHOTO_PADDING = 24
_TITLE_LINES = 3
_WIDE_TITLE_LINES = 4  # the landscape column is narrow and has height to spare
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
    background: str = "#F2F2F2"
    panel: str = "#FFFFFF"
    ink: str = "#141414"
    muted: str = "#4D4D4D"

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
    the link published with the card is an Affiliate Link.
    """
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
        disclosure=phrase(catalog, "card_disclosure") if affiliate else None,
    )


@lru_cache(maxsize=64)
def _font(size: int, bold: bool) -> Any:
    from PIL import ImageFont  # the optional ``cards`` extra

    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(str(_FONTS / name), size)


@lru_cache(maxsize=4096)
def _has_glyph(char: str) -> bool:
    font = _font(32, False)

    def shape(text: str) -> tuple[tuple[int, int], bytes]:
        mask = font.getmask(text)
        return mask.size, bytes(mask)

    return shape(char) != shape("\U0010fffd")  # the "missing glyph" box


def _printable(text: str) -> str:
    """``text`` without what the font cannot draw (emoji, controls, other scripts)."""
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


def _wrap(text: str, fits: Callable[[str], bool], limit: int) -> list[str]:
    """Greedy word wrap into at most ``limit`` lines, breaking words that are too long."""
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
    if len(lines) > limit:
        last = lines[limit - 1]
        while last and not fits(last.rstrip() + _ELLIPSIS):
            last = last[:-1]
        lines = [*lines[: limit - 1], last.rstrip() + _ELLIPSIS]
    return lines


def _width(text: str, size: int, bold: bool) -> int:
    left, _, right, _ = _font(size, bold).getbbox(text)
    return int(right - min(left, 0))


def _height(size: int, bold: bool) -> int:
    return sum(_font(size, bold).getmetrics())


def _fitted(role: str, text: str, sizes: tuple[int, int], bold: bool, width: int) -> TextBox:
    """One whole line, shrunk from ``sizes[0]`` down to ``sizes[1]`` until it fits."""
    text = _whole(text)
    for size in range(sizes[0], sizes[1] - 1, -2):
        measured = _width(text, size, bold)
        if measured <= width:
            return TextBox(role, text, (0, 0, measured, _height(size, bold)), size, bold)
    raise CardError(f"the {role} does not fit on the card")


def _stack(content: CardText, width: int, title_lines: int) -> list[tuple[int, TextBox]]:
    """The text lines under (or beside) the photo, each with the gap above it."""
    title = _printable(content.title)
    if not title:
        raise CardError("the title has nothing the font can draw")
    rows: list[tuple[int, TextBox]] = []
    for index, line in enumerate(
        _wrap(title, lambda t: _width(t, 48, False) <= width, title_lines)
    ):
        box = (0, 0, _width(line, 48, False), _height(48, False))
        rows.append((0 if index else 32, TextBox("title", line, box, 48, False)))
    rows.append((16, _fitted("price", content.price, (128, 64), True, width)))
    for gap, role, text, sizes, bold in (
        (4, "comparison", content.comparison, (36, 30), False),
        (16, "coupon", content.coupon, (44, 30), True),
        (12, "store", content.store, (36, 30), False),
        (32, "disclosure", content.disclosure, (30, 26), False),
    ):
        if text is not None:
            rows.append((gap, _fitted(role, text, sizes, bold, width)))
    return rows


def _placed(rows: list[tuple[int, TextBox]], left: int, top: int) -> list[TextBox]:
    boxes = []
    for gap, row in rows:
        top += gap
        _, _, width, height = row.box
        box = (left, top, left + width, top + height)
        boxes.append(TextBox(row.role, row.text, box, row.size, row.bold))
        top += height
    return boxes


def layout_card(content: CardText, style: CardStyle, card_format: CardFormat) -> Layout:
    """Where the photo and each line go.

    Portrait formats stack brand, photo, and text; the landscape format puts the photo beside
    the text.

    Raises:
        CardError: when a fact cannot be drawn whole.
    """
    width, height = card_format.size
    brand = _fitted("brand", style.brand, (48, 32), True, width - 2 * _MARGIN)
    header = _placed([(0, brand)], _MARGIN, _MARGIN // 2 + 8)
    body_top = header[0].box[3] + 32
    landscape = width > height
    photo_right = width // 2 if landscape else width - _MARGIN
    text_left = photo_right + _MARGIN if landscape else _MARGIN
    title_lines = _WIDE_TITLE_LINES if landscape else _TITLE_LINES
    rows = _stack(content, width - _MARGIN - text_left, title_lines)
    stack_height = sum(gap + row.box[3] for gap, row in rows)
    bottom = height - _MARGIN
    if landscape:
        photo = (_MARGIN, body_top, photo_right, bottom)
        top = max(body_top, body_top + (bottom - body_top - stack_height) // 2)
    else:
        top = bottom - stack_height
        photo = (_MARGIN, body_top, photo_right, top)
    if top + stack_height > bottom or photo[3] - photo[1] < height // 3:
        raise CardError("the text leaves no room for the photo")
    return Layout(photo, (*header, *_placed(rows, text_left, top)))


def render_card(
    photo: ProductImage, content: CardText, style: CardStyle, card_format: CardFormat
) -> bytes:
    """The card as a JPEG.

    Raises:
        CardError: when a fact cannot be drawn whole.
    """
    from PIL import Image, ImageDraw, ImageOps  # the optional ``cards`` extra

    layout = layout_card(content, style, card_format)
    card = Image.new("RGB", card_format.size, style.background)
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle(layout.photo, radius=32, fill=style.panel)
    left, top, right, bottom = layout.photo
    with Image.open(io.BytesIO(photo.data)) as source:
        picture = ImageOps.exif_transpose(source).convert("RGBA")
    room = (right - left - 2 * _PHOTO_PADDING, bottom - top - 2 * _PHOTO_PADDING)
    picture = ImageOps.contain(picture, room, Image.Resampling.LANCZOS)  # never cropped
    offset = ((left + right - picture.width) // 2, (top + bottom - picture.height) // 2)
    card.paste(picture, offset, picture)
    for line in layout.texts:
        color = style.ink if line.role in {"brand", "title", "price", "coupon"} else style.muted
        origin = (line.box[0], line.box[1])
        draw.text(origin, line.text, font=_font(line.size, line.bold), fill=color, anchor="la")
    out = io.BytesIO()
    card.save(out, "JPEG", quality=92, subsampling=0)
    return out.getvalue()
