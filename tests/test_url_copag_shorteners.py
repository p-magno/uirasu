"""Tests for Copag Loja URLs, additional affiliate shorteners, and expanded coupon stores."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from uirasu.domain.coupon import coupon_page, parse_coupons
from uirasu.domain.url import AFFILIATE_SHORTENER_HOSTS, CanonicalUrl
from uirasu.formatting.formatter import Formatter

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def test_copag_product_page_and_direct_cart_sku() -> None:
    prod = CanonicalUrl.parse(
        "https://www.copagloja.com.br/pokemon-celebracao-de-30-anos-treinador-avancado/p?utm_source=x"
    )
    assert prod.retailer == "copag"
    assert prod.native_id == "pokemon-celebracao-de-30-anos-treinador-avancado"
    assert prod.has_native_id
    assert "utm_source" not in prod.value

    cart = CanonicalUrl.parse(
        "https://www.copagloja.com.br/checkout/cart/add?sku=2602&qty=1&seller=1&sc=1"
    )
    assert cart.retailer == "copag"
    assert cart.native_id == "sku-2602"
    assert cart.has_native_id


def test_copag_search_page_has_no_native_id() -> None:
    search = CanonicalUrl.parse(
        "https://www.copagloja.com.br/30%20anos?utmi_p=_&utmi_pc=BuscaFullText"
    )
    assert search.retailer == "copag"
    assert search.native_id is None
    assert not search.has_native_id

    bad_cart = CanonicalUrl.parse("https://www.copagloja.com.br/checkout/cart/add?sku=abc&qty=1")
    assert bad_cart.native_id is None


@pytest.mark.parametrize(
    "host",
    [
        "link.nike.com.br",
        "mercadolivre.com",
        "aoferta.net",
        "divulgador.magalu.com",
    ],
)
def test_additional_shorteners_are_never_treated_as_final_destinations(host: str) -> None:
    assert host in AFFILIATE_SHORTENER_HOSTS


@pytest.mark.parametrize(
    ("text", "expected_store", "expected_title"),
    [
        ("🔥 Cupom Nike\n15% OFF acima de R$ 300: NIKE15", "nike", "Cupom Nike"),
        ("Cupom Netshoes\nR$ 50 OFF em R$ 250: NET50", "netshoes", "Cupom Netshoes"),
        ("Cupom Terabyte\nR$ 100 OFF: TERA100", "terabyte", "Cupom Terabyte"),
        ("Cupom Pichau\n5% OFF: PICHAU5", "pichau", "Cupom Pichau"),
        ("Cupom AliExpress\nR$ 40 OFF em R$ 300: BR40OFF", "aliexpress", "Cupom AliExpress"),
        ("Cupom Copag Loja\n10% OFF: COPAG10", "copag", "Cupom Copag"),
    ],
)
def test_expanded_coupon_store_aliases_and_formatting(
    text: str, expected_store: str, expected_title: str
) -> None:
    (coupon,) = parse_coupons(text, posted_at=T0)
    assert coupon.store == expected_store
    assert coupon_page(coupon.store) is None
    msg = Formatter().coupon(coupon, link=coupon_page(coupon.store))
    assert msg.title == expected_title
    assert msg.link is None
