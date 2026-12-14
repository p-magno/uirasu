"""Offer Cards (ADR 0049, 0056, 0066): size, format, and the price drawn."""

from __future__ import annotations

import io

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, ImageFont

from uirasu.formatting.catalog import CATALOGS
from uirasu.media import cards

pytestmark = pytest.mark.unit

PT_BR = CATALOGS["pt-BR"]
BRAND = cards.Brand(name="uirasu", channel="Hardware", link="t.me/uirasu")


def builtin(_: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Pillow's own font: the same result on every machine."""
    return ImageFont.load_default(size)


def opened(png: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(png))
    assert image.format == "PNG"
    return image


def amber_pixels(image: Image.Image, box: tuple[int, int, int, int]) -> int:
    region = image.convert("RGB").crop(box)
    return sum(1 for pixel in region.get_flattened_data() if pixel == cards.AMBER)


def photo() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (400, 300), (200, 30, 30)).save(out, format="JPEG")
    return out.getvalue()


def test_product_card_draws_the_price_in_amber() -> None:
    png = cards.product_card(
        title="Processador Intel Core Ultra 5 245KF, 14 núcleos, LGA 1851",
        price="R$ 1.299,90",
        store="Pichau",
        niche_label="Hardware",
        previous="de R$ 1.599,90 · 19% abaixo",
        brand=BRAND,
        font=builtin,
    )
    image = opened(png)
    assert image.size == (cards.SIZE, cards.SIZE)
    assert amber_pixels(image, (0, 600, cards.SIZE, 740)) > 1000  # the large price


def test_coupon_card_is_a_square_png() -> None:
    png = cards.coupon_card(
        store="Shopee",
        code="LAURINHO",
        rule="50% de volta em moedas, até 1.000 moedas",
        validity="Válido hoje · limitado",
        call_to_action="Toque no botão para resgatar",
        catalog=PT_BR,
        brand=BRAND,
        font=builtin,
    )
    assert opened(png).size == (cards.SIZE, cards.SIZE)


def test_a_very_long_coupon_code_still_fits_the_ticket() -> None:
    png = cards.coupon_card(
        store="Loja",
        code="CODIGOMUITOMUITOLONGO2026",
        rule="x",
        validity="hoje",
        call_to_action="toque",
        catalog=PT_BR,
        brand=BRAND,
        font=builtin,
    )
    image = opened(png).convert("RGB")
    # outside the ticket (left margin) stays the background colour: the code did not overflow
    assert all(image.getpixel((20, y)) == cards.NIGHT for y in range(420, 660, 10))


def test_perk_card_draws_free_in_green() -> None:
    png = cards.perk_card(
        what="Jogo para PC na Epic Games Store",
        until="Resgate até 18/12",
        catalog=PT_BR,
        brand=BRAND,
        font=builtin,
    )
    region = opened(png).convert("RGB").crop((0, 200, cards.SIZE, 440))
    assert sum(1 for p in region.get_flattened_data() if p == cards.GREEN) > 1000


def test_price_bug_card_has_the_red_band_over_the_photo() -> None:
    png = cards.price_bug_card(
        photo=photo(),
        price="R$ 68,99",
        previous_price="R$ 689,99",
        catalog=PT_BR,
        brand=BRAND,
        font=builtin,
    )
    image = opened(png).convert("RGB")
    assert image.getpixel((10, 10)) == cards.RED
    assert image.getpixel((cards.SIZE // 2, 450)) != cards.NIGHT  # the photo tile is there


def test_every_card_word_comes_from_the_catalog() -> None:
    for key in ("card_coupon_badge", "card_coupon_use", "card_free", "card_price_bug"):
        assert PT_BR[key]


def test_fonts_fall_back_to_pillow_when_none_is_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    weights = list(cards.font_candidates())
    monkeypatch.setattr(cards, "font_candidates", lambda: {w: [] for w in weights})
    cards._system_font.cache_clear()
    try:
        assert cards._system_font(cards.BOLD, 40) is not None
    finally:
        cards._system_font.cache_clear()


def test_wrap_rejects_zero_lines() -> None:
    with pytest.raises(ValueError, match="max_lines"):
        cards.wrap("a b", lambda _: True, 0)


@given(
    words=st.lists(
        st.text(alphabet="abcdefghij", min_size=1, max_size=12), min_size=1, max_size=30
    ),
    width=st.integers(min_value=12, max_value=60),
    max_lines=st.integers(min_value=1, max_value=5),
)
def test_wrap_keeps_lines_within_width_and_count(
    words: list[str], width: int, max_lines: int
) -> None:
    lines = cards.wrap(" ".join(words), lambda t: len(t) <= width, max_lines)
    assert 1 <= len(lines) <= max_lines
    for line in lines:
        # a word longer than the width stands alone on its line; otherwise every line fits
        assert len(line) <= width or " " not in line.removesuffix("…")
    if len(lines) < max_lines or not lines[-1].endswith("…"):
        assert " ".join(lines).replace("…", "").split() == words
