"""Offer images and Offer Cards (issue #146, ADR 0049, ADR 0056, ADR 0064).

Every image here is drawn by the test itself, so no third-party picture is needed.
"""

from __future__ import annotations

import asyncio
import io
from collections.abc import Mapping
from decimal import Decimal

import pytest
from PIL import Image, ImageDraw

from uirasu.adapters.memory_feature_flags import InMemoryFeatureFlags
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.routing import AlertKind
from uirasu.media import (
    MAX_IMAGE_BYTES,
    CardError,
    CardFormat,
    CardStyle,
    CardText,
    ImageError,
    ImageProgram,
    OfferImages,
    card_text,
    layout_card,
    load_image,
    render_card,
)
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
    service = OfferImages(http, flags, STYLE)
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
    assert result.data == PNG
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


@pytest.mark.parametrize(("program", "url"), [(None, URL), (SHOP, None), (SHOP, "")])
def test_without_a_program_or_an_image_url_there_is_no_image(
    program: ImageProgram | None, url: str | None
) -> None:
    http = FakeHttp()
    assert offer_image(http, program=program, url=url) is None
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
    assert offer_image(http, url=url) is None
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
def test_a_bad_answer_gives_no_image(http: FakeHttp) -> None:
    assert offer_image(http) is None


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
    assert (result.is_card, result.data) == (False, small)


@pytest.mark.parametrize(
    "kind",
    [
        AlertKind.POSSIBLE_PRICE_BUG,
        AlertKind.RESALE_OPPORTUNITY,
        AlertKind.WATCH_MATCH,
        AlertKind.COUPON,
        AlertKind.PERK,
    ],
)
def test_only_promotions_get_a_card(kind: AlertKind) -> None:
    result = offer_image(FakeHttp(), msg=message(kind=kind))
    assert result is not None
    assert not result.is_card


def test_an_alert_with_a_warning_gets_the_plain_image() -> None:
    warned = message(warnings=("O preço pode ter mudado; confira na loja.",))
    assert card_text(warned, affiliate=True) is None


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
        comparison="Mediana recente: R$ 199,90",
        coupon="Cupom: EXEMPLO10",
        disclosure="Link de afiliado",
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
