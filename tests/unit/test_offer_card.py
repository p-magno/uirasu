"""Offer images and Offer Cards (issue #146, ADR 0049, ADR 0056, ADR 0064).

Every image here is drawn by the test itself, so no third-party picture is needed.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import io
from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageStat

import uirasu.media
from uirasu.adapters.memory_feature_flags import InMemoryFeatureFlags
from uirasu.domain.coupon import SAO_PAULO, Coupon
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.formatting.catalog import CARD_SECTIONS, NICHE_TAGS
from uirasu.formatting.formatter import Formatter
from uirasu.media import (
    MAX_IMAGE_BYTES,
    CardError,
    CardFormat,
    CardStyle,
    CardText,
    ImageError,
    ImageProgram,
    OfferImages,
    ProductImage,
    card_text,
    layout_card,
    load_image,
    render_card,
)
from uirasu.media.cards import _needs_sans, _plate_color, _width, _wrap
from uirasu.ports.feature_flags import FLAG_OFFER_CARDS
from uirasu.ports.http_client import (
    HttpRequest,
    HttpResponse,
    ResponseTooLargeError,
    SsrfViolationError,
    TransportError,
)
from uirasu.ports.publisher import AlertFacts, AlertMessage

URL = "https://img.example-shop.com/p/1.png"
SHOP = ImageProgram("example", frozenset({"img.example-shop.com"}), no_edit=False)
NO_EDIT = ImageProgram("strict", frozenset({"img.example-shop.com"}), no_edit=True)
STYLE = CardStyle(brand="Uirasu")


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


def picture(fmt: str = "PNG", size: tuple[int, int] = (600, 500)) -> bytes:
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).ellipse((50, 50, size[0] - 50, size[1] - 50), fill=(30, 90, 160))
    out = io.BytesIO()
    image.save(out, fmt)
    return out.getvalue()


PNG = picture()
NOW = datetime(2026, 12, 22, 1, 30, tzinfo=UTC)  # still 21 December in São Paulo
TODAY = date(2026, 12, 21)


def digest(data: bytes) -> str:
    """Images are compared by this: under CI pytest diffs two unequal ones in full, for minutes."""
    return hashlib.sha256(data).hexdigest()


class FakeHttp:
    def __init__(
        self,
        body: bytes = PNG,
        *,
        status: int = 200,
        headers: Mapping[str, str] | None = None,
        final_url: str | None = None,
        redirects: tuple[str, ...] = (),
        error: Exception | None = None,
    ) -> None:
        self.body, self.status, self.error = body, status, error
        self.headers = {"content-type": "image/png"} if headers is None else headers
        self.final_url, self.redirects = final_url, redirects
        self.requests: list[HttpRequest] = []

    async def fetch(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return HttpResponse(
            status=self.status,
            headers=self.headers,
            body=self.body,
            final_url=self.final_url or request.url,
            redirects=self.redirects,
        )


def message(**changes: object) -> AlertMessage:
    fields: dict[str, object] = {
        "kind": AlertKind.PROMOTION,
        "title": "Fone Bluetooth Exemplo X200",
        "price": "R$ 149,90",
        "link": "https://example.com/p",
        "facts": AlertFacts(store="shopee", price=brl("149.90")),
    }
    fields.update(changes)
    return AlertMessage(**fields)  # type: ignore[arg-type]


def offer_image(
    http: FakeHttp,
    *,
    program: ImageProgram | None = SHOP,
    url: str | None = URL,
    enabled: bool = True,
    msg: AlertMessage | None = None,
    card_format: CardFormat = CardFormat.THREADS,
):
    flags = InMemoryFeatureFlags({FLAG_OFFER_CARDS: enabled})
    service = OfferImages(http, flags, STYLE, clock=lambda: NOW)
    return asyncio.run(
        service.for_alert(
            msg or message(),
            image_url=url,
            program=program,
            card_format=card_format,
            affiliate=True,
        )
    )


@pytest.mark.parametrize(
    ("card_format", "size"),
    [
        (CardFormat.THREADS, (1080, 1350)),
        (CardFormat.PINTEREST, (1000, 1500)),
        (CardFormat.X, (1600, 900)),
    ],
)
def test_card_has_the_expected_size_and_the_price(
    card_format: CardFormat, size: tuple[int, int]
) -> None:
    result = offer_image(FakeHttp(), card_format=card_format)
    assert result is not None
    assert result.is_card
    assert result.mime == "image/jpeg"
    assert (result.width, result.height) == size
    with Image.open(io.BytesIO(result.data)) as card:
        assert card.size == size
    content = card_text(message(), affiliate=True)
    assert content is not None
    boxes = {box.role: box for box in layout_card(content, STYLE, card_format).texts}
    assert boxes["price"].text == "R$ 149,90"
    # the price is drawn: another price gives other pixels inside the price box
    photo = load_image(PNG)
    first = render_card(photo, content, STYLE, card_format)
    other = card_text(message(price="R$ 999,00"), affiliate=True)
    assert other is not None
    second = render_card(photo, other, STYLE, card_format)
    crop = boxes["price"].box
    with Image.open(io.BytesIO(first)) as a, Image.open(io.BytesIO(second)) as b:
        assert a.crop(crop).tobytes() != b.crop(crop).tobytes()


def test_no_edit_program_gets_the_plain_image_untouched() -> None:
    result = offer_image(FakeHttp(), program=NO_EDIT)
    assert result is not None
    assert not result.is_card
    assert digest(result.data) == digest(PNG)
    assert (result.mime, result.width, result.height) == ("image/png", 600, 500)


def test_off_by_default_and_nothing_is_requested() -> None:
    http = FakeHttp()
    service = OfferImages(http, InMemoryFeatureFlags(), STYLE)
    result = asyncio.run(
        service.for_alert(
            message(),
            image_url=URL,
            program=SHOP,
            card_format=CardFormat.X,
            affiliate=True,
        )
    )
    assert result is None
    assert offer_image(http, enabled=False) is None
    assert http.requests == []


def without_photo(msg: AlertMessage | None = None, card_format: CardFormat = CardFormat.THREADS):
    content = card_text(msg or message(), affiliate=True, on=TODAY)
    assert content is not None
    return render_card(None, content, STYLE, card_format)


@pytest.mark.parametrize(("program", "url"), [(None, URL), (SHOP, None), (SHOP, "")])
def test_without_a_program_or_an_image_url_the_card_has_no_photo(
    program: ImageProgram | None, url: str | None
) -> None:
    http = FakeHttp()
    result = offer_image(http, program=program, url=url)
    assert result is not None
    assert (result.is_card, result.mime, result.width, result.height) == (
        True,
        "image/jpeg",
        1080,
        1350,
    )
    assert digest(result.data) == digest(without_photo())
    assert http.requests == []


def test_request_has_a_time_limit_and_a_size_limit() -> None:
    http = FakeHttp()
    offer_image(http)
    (request,) = http.requests
    assert request.method == "GET"
    assert request.timeout_seconds <= 10
    assert request.max_body_bytes == MAX_IMAGE_BYTES


@pytest.mark.parametrize(
    "url",
    [
        "http://img.example-shop.com/p/1.png",
        "https://127.0.0.1/p.png",
        "https://169.254.169.254/latest/meta-data",
        "https://localhost/p.png",
        "https://[::1]/p.png",
        "https://evil.example.net/p.png",
        "https://img.example-shop.com.evil.net/p.png",
        "https://evil.net@img.example-shop.com/p.png",
        "https://img.example-shop.com:8443/p.png",
        "file:///etc/passwd",
        "not a url",
    ],
)
def test_urls_outside_the_official_hosts_are_never_requested(url: str) -> None:
    http = FakeHttp()
    result = offer_image(http, url=url)
    assert result is not None
    assert digest(result.data) == digest(without_photo())
    assert http.requests == []


@pytest.mark.parametrize(
    "http",
    [
        FakeHttp(status=404),
        FakeHttp(headers={"content-type": "text/html"}),
        FakeHttp(headers={}),
        FakeHttp(headers={"content-type": "image/jpeg"}),  # says JPEG, sends PNG
        FakeHttp(b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
        FakeHttp(b""),
        FakeHttp(PNG[: len(PNG) // 2]),  # truncated
        FakeHttp(picture("GIF"), headers={"content-type": "image/gif"}),
        FakeHttp(final_url="https://evil.example.net/p.png"),
        FakeHttp(redirects=("https://evil.example.net/hop",)),
        FakeHttp(error=TransportError("timed out", url=URL)),
        FakeHttp(error=SsrfViolationError("internal", url=URL)),
        FakeHttp(error=ResponseTooLargeError("too large", url=URL)),
    ],
)
def test_a_bad_answer_gives_the_card_without_a_photo(http: FakeHttp) -> None:
    result = offer_image(http)
    assert result is not None
    assert digest(result.data) == digest(without_photo())


def test_a_bad_answer_for_an_alert_that_gets_no_card_gives_no_image() -> None:
    watch = message(kind=AlertKind.WATCH_MATCH)
    assert offer_image(FakeHttp(status=404), msg=watch) is None


def test_too_many_pixels_are_refused_before_decoding() -> None:
    bomb = picture(size=(6000, 5000))
    with pytest.raises(ImageError, match="pixels"):
        load_image(bomb)


@pytest.mark.parametrize("data", [b"", b"nothing", PNG[:40]])
def test_corrupted_bytes_are_not_an_image(data: bytes) -> None:
    with pytest.raises(ImageError):
        load_image(data)


def test_a_tiny_picture_is_sent_plain() -> None:
    small = picture(size=(120, 120))
    result = offer_image(FakeHttp(small))
    assert result is not None
    assert (result.is_card, digest(result.data)) == (False, digest(small))


@pytest.mark.parametrize(
    "kind",
    [
        AlertKind.POSSIBLE_PRICE_BUG,
        AlertKind.RESALE_OPPORTUNITY,
        AlertKind.WATCH_MATCH,
        AlertKind.PERK,
    ],
)
def test_other_kinds_get_no_card(kind: AlertKind) -> None:
    result = offer_image(FakeHttp(), msg=message(kind=kind))
    assert result is not None
    assert not result.is_card
    assert offer_image(FakeHttp(), program=None, msg=message(kind=kind)) is None


def test_an_alert_with_a_warning_gets_the_plain_image() -> None:
    warned = message(warnings=("O preço pode ter mudado; confira na loja.",))
    assert card_text(warned, affiliate=True) is None
    result = offer_image(FakeHttp(), msg=warned)
    assert result is not None
    assert (result.is_card, digest(result.data)) == (False, digest(PNG))


@pytest.mark.parametrize(
    "changes",
    [
        {"details": ("Encerrada: esgotou ou o preço subiu.", "Frete grátis")},
        {"seller": "Atenção: vendedor com reputação abaixo do mínimo"},
    ],
)
def test_an_ended_promotion_or_a_seller_to_watch_gets_no_card(changes: dict[str, object]) -> None:
    warned = message(**changes)
    assert card_text(warned, affiliate=True) is None
    result = offer_image(FakeHttp(), msg=warned)
    assert result is not None
    assert not result.is_card


def test_what_the_formatter_writes_for_those_two_stops_the_card() -> None:
    raw = RawOffer(title="Fone", price="99,90", source="x", observed_at=NOW, url=URL)
    offer = OfferNormalizer(MARKET_BR).normalize(raw)
    watched = SellerReliability(ReliabilityLevel.CAUTION, "Few sales.")
    alert = partial(Formatter().alert, offer, kind=AlertKind.PROMOTION, link=URL)
    assert card_text(alert(), affiliate=True) is not None
    assert card_text(alert(ended=True), affiliate=True) is None
    assert card_text(alert(seller=watched), affiliate=True) is None


@pytest.mark.parametrize("empty", ["", "  "])
def test_an_empty_code_or_percentage_is_refused(empty: str) -> None:
    code = CardText(title="Cupom", price="10% OFF", coupon=empty, is_coupon=True)
    percentage = CardText(title="Fone", price="R$ 99,90", discount=empty)
    for content in (code, percentage):
        with pytest.raises(CardError):
            render_card(None, content, STYLE, CardFormat.THREADS)


def test_a_percentage_label_is_measured_in_the_font_that_draws_it() -> None:
    content = CardText(title="Fone", price="R$ 99,90", discount="10%", discount_label="Ωμέγα\nЖ")
    layout = layout_card(content, STYLE, CardFormat.THREADS, photo=False)
    for line in layout.texts:
        if line.role == "discount_label":
            assert line.sans == _needs_sans(line.text)
            needed = _width(line.role, line.text, line.size, line.sans)
            assert line.box[2] - line.box[0] >= needed


def test_a_one_pixel_photo_does_not_break_the_plate() -> None:
    dot = Image.new("RGBA", (1, 1), "white")
    assert _plate_color(dot, "#ffffff") == "#ffffff"


def test_card_text_holds_only_facts_of_the_offer() -> None:
    content = card_text(
        message(
            coupon="Cupom: EXEMPLO10",
            seller="Vendedor verificado",
            details=("Texto livre que não entra",),
            facts=AlertFacts(
                store="shopee",
                price=brl("149.90"),
                reference_price=brl("400"),
                median_price=brl("199.90"),
            ),
        ),
        affiliate=True,
        market=MARKET_BR,
    )
    assert content == CardText(
        title="Fone Bluetooth Exemplo X200",
        price="R$ 149,90",
        store="Shopee",
        comparison="Preço comum: R$ 199,90",
        coupon="Cupom: EXEMPLO10",
        discount="25,0%",
        discount_label="abaixo do\npreço comum",
    )


@pytest.mark.parametrize(
    "facts",
    [
        None,
        AlertFacts(store="shopee", price=brl("149.90")),
        AlertFacts(price=brl("149.90"), median_price=brl("149.90")),
    ],
)
def test_without_an_old_price_no_comparison_is_drawn(facts: AlertFacts | None) -> None:
    content = card_text(message(facts=facts), affiliate=False)
    assert content is not None
    assert content.comparison is None
    assert content.disclosure is None
    roles = {box.role for box in layout_card(content, STYLE, CardFormat.X).texts}
    assert "comparison" not in roles
    assert "disclosure" not in roles


@pytest.mark.parametrize("card_format", list(CardFormat))
@pytest.mark.parametrize("title", ["Palavra comprida " * 20, "A" * 300])
def test_a_long_title_is_cut_with_an_ellipsis(card_format: CardFormat, title: str) -> None:
    content = CardText(title=title, price="R$ 10,00")
    texts = layout_card(content, STYLE, card_format).texts
    lines = [box for box in texts if box.role == "title"]
    assert 1 <= len(lines) <= (4 if card_format is CardFormat.X else 3)
    assert lines[-1].text.endswith("…")
    assert all(box.box[2] <= card_format.size[0] for box in texts)


def test_a_word_too_long_for_a_line_is_broken_where_the_line_is_full() -> None:
    fitted = []

    def fits(text: str) -> bool:
        fitted.append(text)
        return len(text) <= 7

    lines, cut = _wrap("ab " + "x" * 300, fits, limit=100)
    assert (lines, cut) == (["ab", *["x" * 7] * 42, "x" * 6], False)
    assert len(fitted) < 600  # about nine tries a line, not one for each letter


def test_characters_the_font_cannot_draw_are_left_out() -> None:
    content = CardText(title="Fone \U0001f525 ação 漢 ​X200", price="R$ 10,00")
    (line,) = [b for b in layout_card(content, STYLE, CardFormat.X).texts if b.role == "title"]
    assert line.text == "Fone ação X200"


@pytest.mark.parametrize(
    "content",
    [
        CardText(title="Fone", price="R$ " + "9" * 80),
        CardText(title="Fone", price="R$ 10,00", coupon="Cupom: " + "X" * 200),
        CardText(title="\U0001f525\U0001f525", price="R$ 10,00"),
    ],
)
def test_a_fact_that_does_not_fit_is_never_cut(content: CardText) -> None:
    with pytest.raises(CardError):
        layout_card(content, STYLE, CardFormat.THREADS)


def test_a_card_that_cannot_be_drawn_falls_back_to_the_plain_image() -> None:
    result = offer_image(FakeHttp(), msg=message(price="R$ " + "9" * 80))
    assert result is not None
    assert not result.is_card


def test_transparency_is_drawn_on_white() -> None:
    clear = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    out = io.BytesIO()
    clear.save(out, "PNG")
    content = CardText(title="Fone", price="R$ 10,00")
    data = render_card(load_image(out.getvalue()), content, STYLE, CardFormat.THREADS)
    left, top, right, bottom = layout_card(content, STYLE, CardFormat.THREADS).photo
    with Image.open(io.BytesIO(data)) as card:
        assert min(card.getpixel(((left + right) // 2, (top + bottom) // 2))) > 245


@pytest.mark.parametrize("brand", ["", "   "])
def test_the_brand_is_required(brand: str) -> None:
    with pytest.raises(ValueError, match="brand"):
        CardStyle(brand=brand)


@pytest.mark.parametrize("hosts", [frozenset(), frozenset({"IMG.example.com"}), {"localhost"}])
def test_a_program_needs_well_formed_official_hosts(hosts: frozenset[str]) -> None:
    with pytest.raises(ValueError, match="host"):
        ImageProgram("x", hosts, no_edit=False)


# --- The owner's visual identity (ADR 0100) ------------------------------------------------

BRAND = Path(uirasu.media.__file__).parent / "brand"
GRAPHITE = (13, 23, 24)  # the harpy's own ground
INK = (29, 27, 23)
BLUE = (30, 90, 160)


def close(pixel: object, color: tuple[int, int, int], tolerance: int = 6) -> bool:
    assert isinstance(pixel, tuple)
    return all(abs(a - b) <= tolerance for a, b in zip(pixel, color, strict=True))


def solid(size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def drawn(
    content: CardText, card_format: CardFormat = CardFormat.THREADS, photo: bytes = PNG
) -> Image.Image:
    data = render_card(load_image(photo), content, STYLE, card_format)
    with Image.open(io.BytesIO(data)) as card:
        return card.convert("RGB")


def boxes_of(content: CardText, card_format: CardFormat = CardFormat.THREADS):
    return {box.role: box for box in layout_card(content, STYLE, card_format).texts}


FACTS = CardText(
    title="Fone Bluetooth Exemplo X200",
    price="R$ 149,90",
    store="Shopee",
    comparison="Preço comum: R$ 199,90",
    coupon="Cupom: EXEMPLO10",
)


@pytest.mark.parametrize("affiliate", [True, False])
def test_the_card_carries_no_advertising_notice(affiliate: bool) -> None:
    content = card_text(message(), affiliate=affiliate)  # ADR 0097: it is in the description
    assert content is not None
    assert content.disclosure is None


@pytest.mark.parametrize(
    ("card_format", "band", "margin"),
    [(CardFormat.THREADS, 150, 60), (CardFormat.PINTEREST, 160, 60), (CardFormat.X, 128, 72)],
)
def test_the_header_is_the_harpy_unchanged_on_its_graphite(
    card_format: CardFormat, band: int, margin: int
) -> None:
    card = drawn(FACTS, card_format)
    assert close(card.getpixel((card.width // 2, 4)), GRAPHITE)
    with Image.open(BRAND / "harpy.png") as source:
        harpy = source.convert("RGBA")
    height = round(band * 0.78)
    width = round(harpy.width * height / harpy.height)
    expected = Image.new("RGBA", (width, height), (*GRAPHITE, 255))
    expected.alpha_composite(harpy.resize((width, height), Image.Resampling.LANCZOS))
    left, top = margin - 8, (band - height) // 2
    got = card.crop((left, top, left + width, top + height))
    difference = ImageStat.Stat(ImageChops.difference(got, expected.convert("RGB"))).mean
    assert max(difference) < 4  # same drawing, same proportions, no recolouring


@pytest.mark.parametrize("card_format", list(CardFormat))
def test_store_comes_above_title_and_price(card_format: CardFormat) -> None:
    boxes = boxes_of(FACTS, card_format)
    assert boxes["store"].box[3] <= boxes["title"].box[1]
    assert boxes["title"].box[3] <= boxes["price"].box[1]
    assert boxes["price"].box[3] <= boxes["comparison"].box[1]


@pytest.mark.parametrize("card_format", list(CardFormat))
@pytest.mark.parametrize("size", [(400, 320), (320, 640), (1200, 400)])
def test_the_photo_is_whole_and_at_most_doubled(
    card_format: CardFormat, size: tuple[int, int]
) -> None:
    card = drawn(FACTS, card_format, solid(size, BLUE))
    red, green, blue = ImageChops.difference(card, Image.new("RGB", card.size, BLUE)).split()
    worst = ImageChops.lighter(ImageChops.lighter(red, green), blue)  # the farthest channel
    found = worst.point(lambda v: 255 if v < 12 else 0).getbbox()
    assert found is not None
    left, top, right, bottom = found
    plate = layout_card(FACTS, STYLE, card_format).photo
    assert plate[0] < left < right < plate[2]
    assert plate[1] < top < bottom < plate[3]
    assert (right - left) / (bottom - top) == pytest.approx(size[0] / size[1], rel=0.02)
    assert right - left <= 2 * size[0] + 1
    assert bottom - top <= 2 * size[1] + 1


def test_the_plate_has_square_corners_and_an_ink_border() -> None:
    card = drawn(FACTS)
    left, top, right, bottom = layout_card(FACTS, STYLE, CardFormat.THREADS).photo
    for corner in [(left, top), (right - 1, top), (left, bottom - 1), (right - 1, bottom - 1)]:
        assert close(card.getpixel(corner), INK, 40)


@pytest.mark.parametrize(
    ("color", "mat"),
    [
        ((255, 255, 255), (255, 255, 255)),
        ((251, 252, 251), (251, 252, 251)),
        (BLUE, (255, 253, 248)),
    ],
)
def test_the_plate_takes_the_white_of_a_white_photo(
    color: tuple[int, int, int], mat: tuple[int, int, int]
) -> None:
    card = drawn(FACTS, photo=solid((600, 500), color))
    left, top, _, _ = layout_card(FACTS, STYLE, CardFormat.THREADS).photo
    assert close(card.getpixel((left + 8, top + 8)), mat, 2)


def test_the_currency_symbol_is_small_and_raised() -> None:
    card = drawn(FACTS)
    crop = card.crop(boxes_of(FACTS)["price"].box).convert("L")
    ink = crop.point(lambda v: 255 if v < 128 else 0)
    columns = [ink.crop((x, 0, x + 1, ink.height)).getbbox() for x in range(ink.width)]
    start = next(x for x, found in enumerate(columns) if found)
    end = next(x for x in range(start, ink.width) if columns[x] is None)
    first_glyph = ink.crop((start, 0, end, ink.height)).getbbox()
    whole = ink.getbbox()
    assert first_glyph is not None
    assert whole is not None
    tallest = whole[3] - whole[1]
    assert first_glyph[3] - first_glyph[1] < 0.55 * tallest
    assert first_glyph[1] - whole[1] < 0.2 * tallest


def test_the_coupon_sits_beside_the_common_price_on_portrait() -> None:
    boxes = boxes_of(FACTS)
    coupon, comparison = boxes["coupon"].box, boxes["comparison"].box
    assert coupon[2] == 1080 - 60
    assert coupon[1] < comparison[3]
    assert comparison[1] < coupon[3]
    alone = boxes_of(CardText(title="Fone", price="R$ 10,00", coupon="Cupom: X10"))
    assert alone["coupon"].box[0] == 60


def test_the_landscape_card_puts_a_700px_plate_beside_the_text() -> None:
    layout = layout_card(FACTS, STYLE, CardFormat.X)
    assert (layout.photo[0], layout.photo[2]) == (72, 772)
    header_and_footer = {"brand", "section"}
    assert all(box.box[0] >= 828 for box in layout.texts if box.role not in header_and_footer)


def test_a_title_shrinks_before_it_is_cut() -> None:
    title = "Notebook Exemplo de 15 polegadas com 16 GB de memória, SSD de 512 GB e tela "
    title += "antirreflexo para estudo e trabalho em casa"
    content = CardText(title=title, price="R$ 10,00")
    lines = [
        box for box in layout_card(content, STYLE, CardFormat.THREADS).texts if box.role == "title"
    ]
    assert " ".join(line.text for line in lines) == title
    assert 40 <= lines[0].size < 54


def test_characters_the_serif_lacks_are_still_drawn() -> None:
    crops = []
    for title in ("ΩΩΩ", "✓✓✓"):
        content = CardText(title=title, price="R$ 10,00")
        line = boxes_of(content)["title"]
        assert line.text == title
        crops.append(drawn(content).crop(line.box))
    size = (min(c.width for c in crops), min(c.height for c in crops))
    difference = ImageChops.difference(*(c.crop((0, 0, *size)) for c in crops))
    assert difference.convert("L").point(lambda v: 255 if v > 80 else 0).getbbox() is not None


# --- Coupons, cards without a photo, the discount, the section and date (ADR 0100) ----------

FEATHER = (203, 212, 223)
HIGHLIGHT = (10, 107, 74)
MARGINS = {CardFormat.THREADS: 60, CardFormat.PINTEREST: 60, CardFormat.X: 72}
BANDS = {CardFormat.THREADS: 150, CardFormat.PINTEREST: 160, CardFormat.X: 128}


def coupon_message(**changes: object) -> AlertMessage:
    fields: dict[str, object] = {
        "store": "kabum",
        "code": "SOM20",
        "discount": Decimal("10"),
        "minimum": brl("199"),
        "cap": brl("60"),
        "valid_until": datetime(2026, 12, 24, 23, 59, tzinfo=SAO_PAULO),
    }
    ended = bool(changes.pop("ended", False))
    fields.update(changes)
    coupon = Coupon(**fields)  # type: ignore[arg-type]
    return Formatter().coupon(coupon, link="https://example.com/c", ended=ended)


def coupon_text(**changes: object) -> CardText:
    content = card_text(coupon_message(**changes), affiliate=True, on=TODAY)
    assert content is not None
    return content


def texts_of(content: CardText, role: str, card_format: CardFormat = CardFormat.THREADS):
    return [box for box in layout_card(content, STYLE, card_format).texts if box.role == role]


def has_color(image: Image.Image, color: tuple[int, int, int], tolerance: int = 10) -> bool:
    difference = ImageChops.difference(image, Image.new("RGB", image.size, color)).split()
    worst = ImageChops.lighter(ImageChops.lighter(difference[0], difference[1]), difference[2])
    return worst.point(lambda v: 255 if v <= tolerance else 0).getbbox() is not None


def test_a_coupon_becomes_card_text_with_the_facts_of_the_message() -> None:
    assert coupon_text() == CardText(
        title="Cupom KaBuM!",
        price="10% OFF",
        coupon="SOM20",
        details=(
            "Em compras acima de R$ 199,00",
            "Desconto máximo de R$ 60,00",
            "Válido até 24/12 às 23h59",
        ),
        section="Cupons",
        date="21 de dezembro",
        is_coupon=True,
    )


def test_an_ended_coupon_or_one_without_a_code_gets_no_card() -> None:
    assert card_text(coupon_message(ended=True), affiliate=True) is None
    assert card_text(message(kind=AlertKind.COUPON, coupon=None), affiliate=True) is None
    assert offer_image(FakeHttp(), program=None, msg=coupon_message(ended=True)) is None


@pytest.mark.parametrize("card_format", list(CardFormat))
def test_the_coupon_card_draws_every_condition_and_the_code(card_format: CardFormat) -> None:
    content = coupon_text()
    layout = layout_card(content, STYLE, card_format)
    assert layout.photo is None
    assert layout.frame is not None
    by_role = {box.role: box.text for box in layout.texts}
    assert by_role["heading"] == "Cupom KaBuM!"
    assert by_role["off"] == "10% OFF"
    assert by_role["code"] == "SOM20"
    assert [b.text for b in layout.texts if b.role == "detail"] == list(content.details)
    left, top, right, bottom = layout.frame
    for box in layout.texts:
        if box.role not in {"brand", "section"}:
            assert left < box.box[0] < box.box[2] < right
            assert top < box.box[1] < box.box[3] < bottom
    card = drawn_without_photo(content, card_format)
    assert card.size == card_format.size
    off = next(box for box in layout.texts if box.role == "off")
    assert has_color(card.crop(off.box), HIGHLIGHT)


def drawn_without_photo(
    content: CardText, card_format: CardFormat = CardFormat.THREADS
) -> Image.Image:
    with Image.open(io.BytesIO(render_card(None, content, STYLE, card_format))) as card:
        return card.convert("RGB")


@pytest.mark.parametrize("card_format", list(CardFormat))
def test_the_code_sits_between_two_ink_rules(card_format: CardFormat) -> None:
    content = coupon_text()
    (code,) = texts_of(content, "code", card_format)
    card = drawn_without_photo(content, card_format)
    left, top, right, bottom = code.box
    for y in (top + 2, bottom - 3):
        assert close(card.getpixel((left + 2, y)), INK, 30)
        assert close(card.getpixel((right - 3, y)), INK, 30)


def test_the_longest_code_is_drawn_whole_and_an_impossible_one_refuses_the_card() -> None:
    longest = "W" * 30
    for card_format in CardFormat:
        (code,) = texts_of(coupon_text(code=longest), "code", card_format)
        assert code.text == longest
        assert code.box[2] <= card_format.size[0]
    impossible = CardText(title="Cupom X", price="10% OFF", coupon="W" * 200, is_coupon=True)
    with pytest.raises(CardError):
        layout_card(impossible, STYLE, CardFormat.THREADS)


def test_a_coupon_card_goes_out_and_no_picture_is_ever_requested_for_it() -> None:
    http = FakeHttp()
    result = offer_image(http, msg=coupon_message())
    assert result is not None
    assert result.is_card
    expected = render_card(None, coupon_text(), STYLE, CardFormat.THREADS)
    assert digest(result.data) == digest(expected)
    assert http.requests == []


def test_a_coupon_card_is_off_with_the_flag() -> None:
    assert offer_image(FakeHttp(), program=None, enabled=False, msg=coupon_message()) is None


def test_a_card_without_a_photo_that_cannot_be_drawn_gives_no_image() -> None:
    too_wide = message(price="R$ " + "9" * 80)
    assert offer_image(FakeHttp(), program=None, msg=too_wide) is None


@pytest.mark.parametrize("card_format", list(CardFormat))
def test_without_a_photo_the_plate_shows_the_section(card_format: CardFormat) -> None:
    content = card_text(message(niche="#hardware"), affiliate=True, on=TODAY)
    assert content is not None
    layout = layout_card(content, STYLE, card_format, photo=False)
    assert layout.photo is None
    assert layout.frame == layout_card(content, STYLE, card_format).photo
    (opening,) = [box for box in layout.texts if box.role == "opening"]
    assert opening.text == "Hardware"
    assert layout.frame[0] < opening.box[0] < opening.box[2] < layout.frame[2]
    assert layout.frame[1] < opening.box[1] < opening.box[3] < layout.frame[3]
    card = drawn_without_photo(content, card_format)
    assert has_color(card.crop(opening.box), HIGHLIGHT)


@pytest.mark.parametrize(
    ("content", "word"),
    [
        (CardText(title="Fone", price="R$ 1,00", store="Shopee", section="Áudio"), "Áudio"),
        (CardText(title="Fone", price="R$ 1,00", store="Shopee"), "Shopee"),
        (CardText(title="Fone", price="R$ 1,00"), "Uirasu"),
    ],
)
def test_the_word_on_the_plate_falls_back_to_the_store_then_the_brand(
    content: CardText, word: str
) -> None:
    layout = layout_card(content, STYLE, CardFormat.X, photo=False)
    assert [b.text for b in layout.texts if b.role == "opening"] == [word]


def test_every_niche_tag_has_a_section_name() -> None:
    for locale, tags in NICHE_TAGS.items():
        assert set(CARD_SECTIONS[locale]) == set(tags.values())


@pytest.mark.parametrize(
    ("niche", "section"), [("#audio", "Áudio"), ("#impressao3d", "Impressão 3D"), (None, None)]
)
def test_the_section_comes_from_the_niche_and_the_date_from_the_caller(
    niche: str | None, section: str | None
) -> None:
    content = card_text(message(niche=niche), affiliate=True, on=date(2026, 3, 5))
    assert content is not None
    assert content.section == section
    assert content.date == "5 de março"
    undated = card_text(message(niche=niche), affiliate=True)
    assert undated is not None
    assert undated.date is None


def test_the_service_dates_the_card_with_the_day_in_sao_paulo() -> None:
    result = offer_image(FakeHttp(), program=None, msg=message(niche="#audio"))
    content = card_text(message(niche="#audio"), affiliate=True, on=TODAY)
    assert content is not None
    assert result is not None
    assert content.date == "21 de dezembro"
    expected = render_card(None, content, STYLE, CardFormat.THREADS)
    assert digest(result.data) == digest(expected)


@pytest.mark.parametrize("card_format", list(CardFormat))
@pytest.mark.parametrize(
    ("section", "day"),
    [("Áudio", "21 de dezembro"), ("Eletrodomésticos", "30 de setembro"), (None, "1 de maio")],
)
def test_the_section_and_date_sit_on_the_right_of_the_header_clear_of_the_logo(
    card_format: CardFormat, section: str | None, day: str
) -> None:
    content = CardText(title="Fone", price="R$ 10,00", section=section, date=day)
    lines = texts_of(content, "section", card_format)
    drawn_text = " · ".join(line.text for line in lines)
    assert drawn_text == (f"{section} · {day}" if section else day)
    margin, band = MARGINS[card_format], BANDS[card_format]
    with Image.open(BRAND / "harpy.png") as harpy, Image.open(BRAND / "wordmark.png") as name:
        harpy_width = round(harpy.width * round(band * 0.78) / harpy.height)
        name_width = round(name.width * round(band * 0.5) / name.height)
    logo_right = margin - 8 + harpy_width + 14 + name_width
    card = drawn(content, card_format)
    for line in lines:
        assert logo_right < line.box[0] < line.box[2] <= card_format.size[0] - margin + 8
        assert line.box[3] <= band
        assert has_color(card.crop(line.box), FEATHER, 40)


@pytest.mark.parametrize("card_format", list(CardFormat))
def test_the_brand_signs_the_foot_of_the_card(card_format: CardFormat) -> None:
    content = FACTS
    (brand,) = texts_of(content, "brand", card_format)
    layout = layout_card(content, STYLE, card_format)
    assert layout.photo is not None
    width, height = card_format.size
    assert brand.box[2] == width - MARGINS[card_format]
    assert brand.box[1] > max(layout.photo[3], texts_of(content, "price", card_format)[0].box[3])
    assert brand.box[3] <= height
    card = drawn(content, card_format)
    assert close(card.getpixel((width // 2, height - 72)), INK, 30)  # the rule above it


@pytest.mark.parametrize(
    ("price", "median", "shown"),
    [
        ("149.90", "199.90", "25,0%"),
        ("489.90", "649.00", "24,5%"),
        ("199.90", "199.90", None),
        ("250", "199.90", None),
        ("99999", "100000", None),
    ],
)
def test_the_discount_is_the_engines_percentage_below_the_common_price(
    price: str, median: str, shown: str | None
) -> None:
    facts = AlertFacts(price=brl(price), median_price=brl(median))
    content = card_text(message(facts=facts), affiliate=True)
    assert content is not None
    assert content.discount == shown
    assert (content.discount_label is None) == (shown is None)


@pytest.mark.parametrize("card_format", list(CardFormat))
def test_the_discount_sits_beside_the_price_in_the_highlight_color(
    card_format: CardFormat,
) -> None:
    content = card_text(
        message(facts=AlertFacts(price=brl("12499"), median_price=brl("14999"))),
        affiliate=True,
    )
    assert content is not None
    content = CardText(
        title=content.title,
        price="R$ 12.499,00",
        discount="16,7%",
        discount_label=content.discount_label,
    )
    (price,) = texts_of(content, "price", card_format)
    (number,) = texts_of(content, "discount", card_format)
    label = texts_of(content, "discount_label", card_format)
    assert [line.text for line in label] == ["abaixo do", "preço comum"]
    assert number.box[0] > price.box[2]
    assert number.box[3] <= label[0].box[1]
    assert label[0].box[3] <= label[1].box[1]
    assert max(number.box[2], label[1].box[2]) <= card_format.size[0] - MARGINS[card_format]
    card = drawn(content, card_format)
    assert has_color(card.crop(number.box), HIGHLIGHT)
    rule_x = number.box[0] - 26
    assert close(card.getpixel((rule_x, (number.box[1] + label[1].box[3]) // 2)), INK, 60)


def test_the_renderer_decodes_only_jpeg_png_and_webp() -> None:
    out = io.BytesIO()
    Image.new("I", (400, 400), 5).save(out, "TIFF")  # the mode the Pillow advisory needs
    crafted = ProductImage(out.getvalue(), "image/png", 400, 400)
    with pytest.raises(OSError, match="cannot identify image"):
        render_card(crafted, FACTS, STYLE, CardFormat.THREADS)


def test_nothing_in_the_engine_uses_pillow_imagemath() -> None:
    """The pip-audit exception for GHSA-rr9w-vmjp-9cg9 rests on this."""
    source = Path(uirasu.media.__file__).parents[1]
    for module in source.rglob("*.py"):
        names = set()
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                names.add(node.module or "")
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.Attribute):
                names.add(node.attr)
        assert not any("ImageMath" in name for name in names), module
