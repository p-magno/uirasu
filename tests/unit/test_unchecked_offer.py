"""An Offer whose store link was not opened: name, price, post address and lists (ADR 0116)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from uirasu.domain.money import MARKET_BR, MARKET_PT, Market
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.subscriber_watch import SubscriberWatch, WatchDraft, WatchStatus
from uirasu.domain.unchecked_offer import (
    offers_several_products,
    public_post_url,
    same_deal,
    without_links,
)
from uirasu.domain.url import AFFILIATE_SHORTENER_HOSTS

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
VE_850 = "Fonte Acme Turbo Drive II VE 850W 80 Plus Gold"


def offer(title: str, price: str = "440", *, url: str | None = None, market: Market = MARKET_BR):
    return OfferNormalizer(market).normalize(
        RawOffer(title=title, price=Decimal(price), source="group", observed_at=T0, url=url)
    )


def watch(*words: str, ceiling: str = "500") -> SubscriberWatch:
    fields = {"name": "Fonte", "required_words": list(words), "max_price": ceiling}
    draft = WatchDraft.from_fields(fields, MARKET_BR)
    return SubscriberWatch("w-1", "s-1", draft, WatchStatus.ACTIVE, 1, T0, T0)


class TestTheWatchReadsOnlyNameAndPrice:
    """The request ``"turbo drive" ve 850w; até: 500`` against titles as groups write them."""

    WATCH = watch("turbo drive", "ve", "850w")

    @pytest.mark.parametrize(
        ("title", "price"),
        [
            ("Fonte Acme Turbo Drive II VE, 850W, 80 Plus Gold, Full Modular, PFC Ativo", "365"),
            ("Fonte Acme Turbo Drive Ii Ve 850W Modular 80 Plus Gold", "427.97"),
            ("Fonte Acme Turbo Drive II VE 850W Gold 80 Plus totalmente modular", "500"),
        ],
    )
    def test_the_right_model_up_to_the_ceiling_matches(self, title: str, price: str) -> None:
        assert self.WATCH.matches(offer(title, price))

    @pytest.mark.parametrize(
        ("title", "price"),
        [
            (VE_850, "500.01"),
            ("Fonte Acme Turbo Drive II VE 750W Gold Modular", "449"),
            ("Fonte Acme Turbo Drive II 850W 80 Plus Gold ATX 3.0", "400"),
            ("Fonte Acme Turbo Drive II VE 1200W Gold", "400"),
            ("Fonte Acme Vortex 850W 80 Plus Gold", "400"),
            ("Fonte Zeta Prime Gold 850 V3 850W", "341"),
        ],
    )
    def test_another_model_or_a_higher_price_does_not(self, title: str, price: str) -> None:
        assert not self.WATCH.matches(offer(title, price))


class TestSameDeal:
    @pytest.mark.parametrize(
        ("one", "other"),
        [
            ((VE_850, "440"), (VE_850, "440")),
            ((VE_850, "440"), ("fonte acme TURBO DRIVE ii ve, 850w, gold 80 plus", "440")),
            ((VE_850, "440"), (f"{VE_850}, ATX 3.1, Full Modular", "440")),
            ((VE_850, "427"), (VE_850, "427.97")),  # one group leaves the cents out
        ],
    )
    def test_the_same_name_and_price_in_two_groups(self, one, other) -> None:
        assert same_deal(offer(*one), offer(*other))
        assert same_deal(offer(*other), offer(*one))

    @pytest.mark.parametrize(
        ("one", "other"),
        [
            ((VE_850, "440"), (VE_850, "439")),
            ((VE_850, "440"), (VE_850.replace("850W", "750W"), "440")),
            ((VE_850, "440"), ("Fonte Zeta Max 850W 80 Plus Gold", "440")),
            (("Capa para Tablet Nimbus", "50"), ("Capa para Tablet Stratus", "50")),
        ],
    )
    def test_another_price_or_model_is_another_deal(self, one, other) -> None:
        assert not same_deal(offer(*one), offer(*other))
        assert not same_deal(offer(*other), offer(*one))

    def test_a_checked_link_is_compared_by_its_title(self) -> None:
        checked = offer(VE_850, url="https://www.amazon.com.br/dp/B000000001")
        assert same_deal(checked, offer(VE_850))

    def test_a_checked_title_without_any_name_is_no_deal(self) -> None:
        checked = offer("Oferta imperdível", url="https://www.amazon.com.br/dp/B000000001")
        assert not same_deal(checked, offer(VE_850))
        assert not same_deal(offer(VE_850), checked)

    def test_markets_are_never_mixed(self) -> None:
        assert not same_deal(offer(VE_850), offer(VE_850, market=MARKET_PT))


class TestPublicPostUrl:
    @pytest.mark.parametrize(
        "url",
        ["https://t.me/canal_exemplo/42", "https://t.me/CanalExemplo/1", "https://t.me/a_b1/9"],
    )
    def test_the_address_of_a_public_post(self, url: str) -> None:
        assert public_post_url(url) == url

    @pytest.mark.parametrize(
        "url",
        [
            None,
            "",
            42,
            "https://t.me/c/1234567890/42",  # private channel: only members can open it
            "https://t.me/+AbCdEfGhIj",  # an invitation is not a post
            "https://t.me/joinchat/42",
            "https://t.me/share/42",
            "https://t.me/addlist/42",
            "https://t.me/JoinChat/42",
            "https://t.me/canal_exemplo",
            "https://t.me/canal_exemplo/0",
            "https://t.me/canal_exemplo/007",
            "https://t.me/canal_exemplo/42?url=https://meli.la/1abc",
            "https://t.me/canal_exemplo/42#x",
            "https://t.me/canal_exemplo/42/",
            "https://t.me/canal_exemplo/42\n",
            "https://t.me/canal_exemplo/\u0664\u0662",
            "http://t.me/canal_exemplo/42",
            "https://t.me.example.com/canal_exemplo/42",
            "https://meli.la/1abc",
            "https://example.com/t.me/canal_exemplo/42",
        ],
    )
    def test_anything_else_is_not(self, url: object) -> None:
        assert public_post_url(url) is None


class TestWithoutLinks:
    @pytest.mark.parametrize("host", sorted(AFFILIATE_SHORTENER_HOSTS))
    def test_no_shortener_survives(self, host: str) -> None:
        for link in (f"https://{host}/1AbC?x=1", f"{host}/1AbC", host, host.upper()):
            assert without_links(f"Fonte Acme {link} 850W") == "Fonte Acme 850W"

    @pytest.mark.parametrize(
        ("text", "clean"),
        [
            ("Fonte Acme HTTPS://MELI.LA/1abc", "Fonte Acme"),
            ("Fonte (https://meli.la/1abc) 850W", "Fonte 850W"),
            ("Fonte www.loja.com.br 850W", "Fonte 850W"),
            ("Fonte loja.com.br/p/1?tag=outro-20 850W", "Fonte 850W"),
            ("Fonte tg://resolve?domain=x 850W", "Fonte 850W"),
            ("Fonte:https://meli.la/1abc", "Fonte:"),
            ("https://meli.la/1abc", ""),
        ],
    )
    def test_other_ways_to_write_a_link(self, text: str, clean: str) -> None:
        assert without_links(text) == clean

    @pytest.mark.parametrize(
        "text",
        [
            "Fonte Acme Turbo Drive II VE, 850W, ATX 3.1/PCIe 5.1, conector 12V-2x6",
            "SSD M.2 NVMe 1TB PCIe 4.0 x4",
            "Teclado USB 3.2/USB-C, AM4/AM5",
            "Monitor 24.5 Full HD S.A.",
        ],
    )
    def test_a_product_name_is_kept_as_written(self, text: str) -> None:
        assert without_links(text) == text


ONE_PRODUCT = """Fonte Acme Turbo Drive II VE 850W - R$ 529,99

R$ 365 no Pix
R$ 400 em 10x
-CUPOM: EXEMPLO10

https://meli.la/1abc
"""
COUPON_PAGE = """Fonte Acme Turbo Drive II VE 850W
R$ 434
-Resgate o cupom de R$ 20 OFF acima de R$ 200:
https://s.shopee.com.br/1abc
-Link do produto:
https://s.shopee.com.br/2abc
"""
BONUS = """Kit Antena Nimbus Mini - R$ 300
https://s.shopee.com.br/1abc
Receba R$ 200 na assinatura do plano
https://example.com/plano
"""
# The layouts groups use for a list.
SAME_LINE = """Cupom de 15% OFF em fontes selecionadas: EXEMPLO15
Lista: https://tidd.ly/1abc
Zeta Mini 500W - R$ 145
https://tidd.ly/2abc
Acme Turbo Drive II VE 850W - R$ 468
https://tidd.ly/3abc
"""
PRICE_BELOW = """Caderno Acme 96 folhas
R$ 8
https://meli.la/1abc
Caneta Acme azul
R$ 9
https://meli.la/2abc
"""
VARIANT = """Water Cooler Acme Gelo 360mm
R$ 199
https://www.example.com/produto/1/a
-120mm = R$ 99
https://www.example.com/produto/2/b
"""
WITH_COUPON = """Fonte Acme Turbo Drive II VE 850W
R$ 440 com cupom EXEMPLO10
https://meli.la/1abc
Fonte Zeta Mini 500W
R$ 145 com cupom EXEMPLO10
https://meli.la/2abc
"""


class TestOffersSeveralProducts:
    @pytest.mark.parametrize("text", [SAME_LINE, PRICE_BELOW, VARIANT, WITH_COUPON])
    def test_two_prices_with_a_link_each_is_a_list(self, text: str) -> None:
        assert offers_several_products(text)

    @pytest.mark.parametrize("text", [ONE_PRODUCT, COUPON_PAGE, BONUS, "", "R$ 10\nR$ 20\nR$ 30"])
    def test_one_product_is_not(self, text: str) -> None:
        assert not offers_several_products(text)

    def test_a_link_before_any_price_is_not_an_offer(self) -> None:
        assert not offers_several_products("Lojas: meli.la/1abc\nMouse R$ 35\nmeli.la/2abc")

    def test_a_price_and_its_link_on_the_same_line_count(self) -> None:
        text = "Mouse R$ 35 https://meli.la/1abc\nFonte R$ 440 meli.la/2abc"
        assert offers_several_products(text)
        assert not offers_several_products(text.splitlines()[0])
