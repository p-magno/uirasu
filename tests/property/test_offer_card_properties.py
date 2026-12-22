"""Properties of the Offer Card layout and of the image URL check (issue #146)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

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
