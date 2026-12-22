"""Properties of the Offer Card layout and of the image URL check (issue #146)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from uirasu.formatting.catalog import CARD_SECTIONS
from uirasu.media import (
    CardError,
    CardFormat,
    CardStyle,
    CardText,
    ImageError,
    ImageProgram,
    allowed_image_url,
    layout_card,
    load_image,
)

STYLE = CardStyle(brand="Uirasu")
PROGRAM = ImageProgram("example", frozenset({"img.example-shop.com"}), no_edit=False)


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


@settings(max_examples=60, deadline=None)
@given(
    title=st.text(min_size=1, max_size=300),
    cents=st.integers(min_value=1, max_value=10**10),
    coupon=st.one_of(st.none(), st.text(alphabet="ABC123", min_size=1, max_size=20)),
    card_format=st.sampled_from(list(CardFormat)),
)
def test_text_stays_inside_the_card_and_never_overlaps(
    title: str, cents: int, coupon: str | None, card_format: CardFormat
) -> None:
    price = f"R$ {cents // 100},{cents % 100:02d}"
    content = CardText(title=title, price=price, coupon=coupon, disclosure="Link de afiliado")
    try:
        layout = layout_card(content, STYLE, card_format)
    except CardError:
        return  # a title with nothing drawable
    width, height = card_format.size
    boxes = [layout.photo, *(box.box for box in layout.texts)]
    for left, top, right, bottom in boxes:
        assert 0 <= left < right <= width
        assert 0 <= top < bottom <= height
    for index, first in enumerate(boxes):
        assert not any(_overlap(first, other) for other in boxes[index + 1 :])
    assert [b.text for b in layout.texts if b.role == "price"] == [price]


@given(st.text(max_size=120))
def test_an_accepted_url_is_always_https_on_an_official_host(url: str) -> None:
    try:
        checked = allowed_image_url(PROGRAM, url)
    except ImageError:
        return
    assert checked.startswith("https://img.example-shop.com/")


@settings(deadline=None)
@given(st.binary(max_size=400))
def test_random_bytes_are_refused_with_one_error_type(data: bytes) -> None:
    try:
        load_image(data)
    except ImageError:
        return
    raise AssertionError("random bytes were accepted as an image")


_SECTIONS = st.sampled_from([None, "Cupons", *CARD_SECTIONS["pt-BR"].values()])
_DATES = st.sampled_from([None, "1 de maio", "30 de setembro", "28 de fevereiro"])
_CODES = st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", min_size=4, max_size=30)


def _money(cents: int) -> str:
    whole = f"{cents // 100:,}".replace(",", ".")
    return f"R$ {whole},{cents % 100:02d}"


def _check(content: CardText, card_format: CardFormat, *, photo: bool) -> None:
    """Every line is inside the card (and its frame, when there is one); none overlaps."""
    layout = layout_card(content, STYLE, card_format, photo=photo)
    width, height = card_format.size
    plate = layout.photo if layout.frame is None else layout.frame
    assert plate is not None
    boxes = [box.box for box in layout.texts]
    for left, top, right, bottom in [plate, *boxes]:
        assert 0 <= left < right <= width
        assert 0 <= top < bottom <= height
    for index, first in enumerate(boxes):
        assert not any(_overlap(first, other) for other in boxes[index + 1 :])
    for line in layout.texts:
        inside = layout.frame is not None and (content.is_coupon or line.role == "opening")
        if inside and line.role not in {"brand", "section"}:
            assert plate[0] < line.box[0] < line.box[2] < plate[2]
            assert plate[1] < line.box[1] < line.box[3] < plate[3]
        elif layout.photo is not None:
            assert not _overlap(plate, line.box)


@settings(max_examples=80, deadline=None)
@given(
    code=_CODES,
    off=st.one_of(
        st.integers(1, 99).map(lambda n: f"{n}% OFF"),
        st.integers(1, 100_000).map(lambda n: f"R$ {n} OFF"),
    ),
    conditions=st.integers(0, 3),
    day=_DATES,
    card_format=st.sampled_from(list(CardFormat)),
)
def test_every_coupon_of_the_domain_is_drawn_whole(
    code: str, off: str, conditions: int, day: str | None, card_format: CardFormat
) -> None:
    lines = (
        "Em compras acima de R$ 100.000,00",
        "Desconto máximo de R$ 100.000,00",
        "Válido até 31/12 às 23h59",
    )[:conditions]
    content = CardText(
        title="Cupom Mercado Livre",
        price=off,
        coupon=code,
        details=lines,
        section="Cupons",
        date=day,
        is_coupon=True,
    )
    _check(content, card_format, photo=False)


@settings(max_examples=80, deadline=None)
@given(
    words=st.lists(st.sampled_from(["Fone", "Notebook", "de", "16GB", "WWWWWWWW"]), min_size=1),
    cents=st.integers(1, 10**8),
    drop=st.one_of(st.none(), st.integers(1, 999).map(lambda n: f"{n // 10},{n % 10}%")),
    coupon=st.one_of(st.none(), st.just("Cupom: SUPERNATAL2026")),
    section=_SECTIONS,
    day=_DATES,
    photo=st.booleans(),
    card_format=st.sampled_from(list(CardFormat)),
)
def test_every_offer_fits_with_or_without_a_photo(
    words: list[str],
    cents: int,
    drop: str | None,
    coupon: str | None,
    section: str | None,
    day: str | None,
    photo: bool,
    card_format: CardFormat,
) -> None:
    content = CardText(
        title=" ".join(words[:60]),
        price=_money(cents),
        store="Mercado Livre",
        comparison=None if drop is None else f"Preço comum: {_money(cents * 2)}",
        coupon=coupon,
        discount=drop,
        discount_label=None if drop is None else "abaixo do\npreço comum",
        section=section,
        date=day,
    )
    _check(content, card_format, photo=photo)


@pytest.mark.parametrize("card_format", list(CardFormat))
def test_the_fullest_offer_fits(card_format: CardFormat) -> None:
    content = CardText(
        title="WWWWWWWW " * 40,
        price="R$ 1.000.000,00",
        store="Mercado Livre",
        comparison="Preço comum: R$ 2.000.000,00",
        coupon="Cupom: SUPERNATAL2026",
        discount="99,9%",
        discount_label="abaixo do\npreço comum",
        section="Eletrodomésticos",
        date="30 de setembro",
    )
    _check(content, card_format, photo=True)
    _check(content, card_format, photo=False)
