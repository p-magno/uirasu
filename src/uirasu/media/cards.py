"""Offer Cards: the images an alert carries when it has no product photo of its own (ADR 0049, 0056, 0066).

Four templates, all 1080 x 1080 PNG with the same footer (brand, channel, channel link), designed in
``docs/DESIGN-SYSTEM.md``:

- ``product_card``: a product with no photo, the name and the price become the image;
- ``coupon_card``: a coupon, drawn as a ticket with the code in large letters;
- ``perk_card``: a free Perk (a game, an AI plan, app credit);
- ``price_bug_card``: a possible price bug, a red warning band over the product photo.

A product that has its photo is posted with the photo itself, never with a card. Every word drawn
comes from the alert text catalog of the market's locale (ADR 0032), so a card never falls back to
another language. Rendering needs Pillow, the optional ``uirasu[cards]`` extra (ADR 0056).

Fonts are looked up in ``font_candidates``: Inter when it is installed, then the system fonts of
Windows (Segoe UI), macOS (Avenir Next) and Linux (DejaVu Sans); with none of them the card uses
Pillow's built-in font, which keeps tests and CI independent of installed fonts.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from uirasu.formatting.catalog import phrase

__all__ = [
    "SIZE",
    "Brand",
    "coupon_card",
    "font_candidates",
    "perk_card",
    "price_bug_card",
    "product_card",
    "wrap",
]

SIZE = 1080
_MARGIN = 64
_FOOTER = 96

NIGHT = (15, 23, 42)
NIGHT_2 = (30, 41, 59)
PAPER = (248, 250, 252)
SLATE = (148, 163, 184)
SLATE_DARK = (100, 116, 139)
AMBER = (245, 158, 11)
GREEN = (34, 197, 94)
RED = (239, 68, 68)
WHITE = (255, 255, 255)

# Weights used by the templates, heaviest last.
REGULAR, MEDIUM, SEMIBOLD, BOLD, HEAVY = "regular", "medium", "semibold", "bold", "heavy"

FontLoader = Callable[[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont]


@dataclass(frozen=True, slots=True)
class Brand:
    """The footer of every card: the brand word, the channel name, and the channel link."""

    name: str
    channel: str
    link: str


def font_candidates() -> dict[str, list[tuple[Path, int]]]:
    """For each weight, the font files tried in order, with the face index inside a collection."""
    win = Path("C:/Windows/Fonts")
    mac = Path("/System/Library/Fonts/Avenir Next.ttc")
    linux = Path("/usr/share/fonts/truetype/dejavu")
    inter = [Path.home() / "Library/Fonts", Path("/usr/share/fonts/truetype/inter"), win]

    def inter_files(name: str) -> list[tuple[Path, int]]:
        return [(folder / name, 0) for folder in inter]

    return {
        REGULAR: [
            *inter_files("Inter-Regular.ttf"),
            (win / "segoeui.ttf", 0),
            (mac, 7),
            (linux / "DejaVuSans.ttf", 0),
        ],
        MEDIUM: [
            *inter_files("Inter-Medium.ttf"),
            (win / "segoeui.ttf", 0),
            (mac, 5),
            (linux / "DejaVuSans.ttf", 0),
        ],
        SEMIBOLD: [
            *inter_files("Inter-SemiBold.ttf"),
            (win / "seguisb.ttf", 0),
            (mac, 2),
            (linux / "DejaVuSans-Bold.ttf", 0),
        ],
        BOLD: [
            *inter_files("Inter-Bold.ttf"),
            (win / "segoeuib.ttf", 0),
            (mac, 0),
            (linux / "DejaVuSans-Bold.ttf", 0),
        ],
        HEAVY: [
            *inter_files("Inter-Black.ttf"),
            (win / "seguibl.ttf", 0),
            (mac, 8),
            (linux / "DejaVuSans-Bold.ttf", 0),
        ],
    }


@cache
def _system_font(weight: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path, index in font_candidates()[weight]:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size, index=index)
            except OSError:
                continue
    return ImageFont.load_default(size)


def wrap(text: str, fits: Callable[[str], bool], max_lines: int) -> list[str]:
    """Break ``text`` into at most ``max_lines`` lines that ``fits``; the last one ends in "…" if cut.

    A single word too long for a line is kept whole on its own line (it is drawn, slightly wide).
    """
    if max_lines < 1:
        raise ValueError("max_lines must be at least 1.")
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if not current or fits(candidate):
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and not fits(f"{last}…"):
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = f"{last.rstrip('.,;:')}…"
    return lines


class _Canvas:
    def __init__(self, image: Image.Image, font: FontLoader) -> None:
        self.image = image
        self.draw = ImageDraw.Draw(image)
        self.font = font

    def text(self, xy: tuple[float, float], text: str, size: int, weight: str, fill, **kw) -> None:
        self.draw.text(xy, text, font=self.font(weight, size), fill=fill, **kw)

    def width(self, text: str, size: int, weight: str) -> float:
        return self.draw.textlength(text, font=self.font(weight, size))

    def lines(
        self, xy: tuple[int, int], text: str, size: int, weight: str, fill, max_lines: int
    ) -> int:
        """Draw wrapped ``text``; return the y below the last line."""
        x, y = xy
        room = SIZE - 2 * _MARGIN
        for line in wrap(text, lambda t: self.width(t, size, weight) <= room, max_lines):
            self.text((x, y), line, size, weight, fill)
            y += round(size * 1.25)
        return y

    def badge(self, xy: tuple[int, int], text: str, color, size: int = 30) -> None:
        x, y = xy
        height = size + 26
        w = self.width(text, size, BOLD)
        self.draw.rounded_rectangle((x, y, x + w + 40, y + height), radius=height // 2, fill=color)
        self.text((x + 20, y + height / 2), text, size, BOLD, NIGHT, anchor="lm")

    def footer(self, brand: Brand) -> None:
        top = SIZE - _FOOTER
        middle = SIZE - _FOOTER / 2
        self.draw.rectangle((0, top, SIZE, SIZE), fill=NIGHT_2)
        self.text((_MARGIN, middle), brand.name, 40, HEAVY, PAPER, anchor="lm")
        x = _MARGIN + self.width(brand.name, 40, HEAVY) + 16
        self.text((x, middle + 2), brand.channel, 30, MEDIUM, SLATE, anchor="lm")
        self.text((SIZE - _MARGIN, middle + 2), brand.link, 28, MEDIUM, SLATE, anchor="rm")


def _canvas(font: FontLoader | None) -> _Canvas:
    return _Canvas(Image.new("RGB", (SIZE, SIZE), NIGHT), font or _system_font)


def _png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


def product_card(
    *,
    title: str,
    price: str,
    store: str,
    niche_label: str,
    brand: Brand,
    previous: str | None = None,
    font: FontLoader | None = None,
) -> bytes:
    """A product with no photo: niche badge, store, the name (4 lines at most) and the price large.

    ``previous`` is an optional line under the price, such as "de R$ 1.599,90 · 19% abaixo".
    """
    c = _canvas(font)
    c.badge((_MARGIN, 72), niche_label.upper(), AMBER)
    c.text((_MARGIN, 190), store, 40, MEDIUM, SLATE)
    c.lines((_MARGIN, 260), title, 64, SEMIBOLD, PAPER, max_lines=4)
    c.text((_MARGIN, 720), price, _fit(c, price, 130, HEAVY), HEAVY, AMBER, anchor="ls")
    if previous:
        c.text((_MARGIN, 800), previous, 40, MEDIUM, SLATE, anchor="ls")
    c.footer(brand)
    return _png(c.image)


def coupon_card(
    *,
    store: str,
    code: str,
    rule: str,
    validity: str,
    call_to_action: str,
    catalog: Mapping[str, str],
    brand: Brand,
    font: FontLoader | None = None,
) -> bytes:
    """A coupon as a ticket: store and rule on top, the code large, validity under the perforation."""
    c = _canvas(font)
    c.badge((_MARGIN, 72), phrase(catalog, "card_coupon_badge"), AMBER)
    c.text((_MARGIN, 200), store, 56, SEMIBOLD, PAPER)
    c.lines((_MARGIN, 270), rule, 40, MEDIUM, SLATE, max_lines=2)
    x0, y0, x1, y1 = _MARGIN, 380, SIZE - _MARGIN, 700
    c.draw.rounded_rectangle((x0, y0, x1, y1), radius=36, fill=PAPER)
    middle = (y0 + y1) / 2
    for cx in (x0, x1):
        c.draw.ellipse((cx - 36, middle - 36, cx + 36, middle + 36), fill=NIGHT)
    for x in range(x0 + 60, x1 - 60, 36):
        c.draw.line((x, y0 + 230, x + 18, y0 + 230), fill=SLATE, width=4)
    center = SIZE / 2
    c.text((center, y0 + 70), phrase(catalog, "card_coupon_use"), 34, BOLD, SLATE_DARK, anchor="mm")
    room = x1 - x0 - 120
    size = 110
    while size > 40 and c.width(code, size, HEAVY) > room:
        size -= 6
    c.text((center, y0 + 150), code, size, HEAVY, NIGHT, anchor="mm")
    c.text((center, y0 + 275), validity, 36, MEDIUM, SLATE_DARK, anchor="mm")
    c.lines((_MARGIN, 780), call_to_action, 40, MEDIUM, SLATE, max_lines=2)
    c.footer(brand)
    return _png(c.image)


def perk_card(
    *,
    what: str,
    until: str | None,
    catalog: Mapping[str, str],
    brand: Brand,
    font: FontLoader | None = None,
) -> bytes:
    """A free Perk: the free word very large in green, what it is, and until when."""
    c = _canvas(font)
    free = phrase(catalog, "card_free")
    c.badge((_MARGIN, 72), free.upper(), GREEN)
    c.text((_MARGIN, 230), free.upper(), _fit(c, free.upper(), 190, HEAVY), HEAVY, GREEN)
    c.lines((_MARGIN, 470), what, 70, SEMIBOLD, PAPER, max_lines=3)
    if until:
        c.text((_MARGIN, 800), until, 44, MEDIUM, AMBER, anchor="ls")
    c.footer(brand)
    return _png(c.image)


def price_bug_card(
    *,
    photo: bytes,
    price: str,
    previous_price: str | None,
    catalog: Mapping[str, str],
    brand: Brand,
    font: FontLoader | None = None,
) -> bytes:
    """A possible price bug: red band, the product photo on white, the price large and the old one."""
    with Image.open(io.BytesIO(photo)) as opened:
        picture = opened.convert("RGB")
    background = picture.resize((SIZE, SIZE)).filter(ImageFilter.GaussianBlur(40))
    image = Image.blend(background, Image.new("RGB", (SIZE, SIZE), NIGHT), 0.55)
    side = 600
    thumb = picture.copy()
    thumb.thumbnail((side - 40, side - 40))
    tile = Image.new("RGB", (side, side), WHITE)
    tile.paste(thumb, ((side - thumb.width) // 2, (side - thumb.height) // 2))
    mask = Image.new("L", (side, side), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side, side), radius=40, fill=255)
    image.paste(tile, ((SIZE - side) // 2, 150), mask)
    c = _Canvas(image, font or _system_font)
    c.draw.rectangle((0, 0, SIZE, 110), fill=RED)
    band = phrase(catalog, "card_price_bug").upper()
    c.text((SIZE / 2, 55), band, _fit(c, band, 52, HEAVY), HEAVY, PAPER, anchor="mm")
    c.text((_MARGIN, 880), price, _fit(c, price, 120, HEAVY, share=0.6), HEAVY, AMBER, anchor="ls")
    if previous_price:
        was = phrase(catalog, "card_previous", price=previous_price)
        c.text((SIZE - _MARGIN, 870), was, 44, MEDIUM, PAPER, anchor="rs")
    c.footer(brand)
    return _png(c.image)


def _fit(c: _Canvas, text: str, size: int, weight: str, *, share: float = 1.0) -> int:
    """The largest size up to ``size`` at which ``text`` fits ``share`` of the inner width."""
    room = (SIZE - 2 * _MARGIN) * share
    while size > 24 and c.width(text, size, weight) > room:
        size -= 4
    return size
