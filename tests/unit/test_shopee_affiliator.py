"""Shopee Affiliate Links built from the affiliate id (ADR 0095), offline."""

from __future__ import annotations

import asyncio
import socket
from urllib.parse import parse_qs, urlsplit

import pytest

from uirasu.adapters.shopee_affiliator import ShopeeAffiliator, shopee_affiliator
from uirasu.domain.routing import Destination, DestinationKind
from uirasu.domain.url import CanonicalUrl
from uirasu.plugins import PluginError, load_affiliator

pytestmark = pytest.mark.unit

FAKE_ID = "10000000001"  # synthetic
PRODUCT = CanonicalUrl.parse("https://shopee.com.br/product/111/222")


def channel(tag: str | None = "hardware", ident: str = "public-hardware") -> Destination:
    return Destination(ident, DestinationKind.THIRD_PARTY, "terminal", ident, tag)


def build(url: CanonicalUrl, destination: Destination, affiliate_id: str | None = FAKE_ID):
    return asyncio.run(ShopeeAffiliator(affiliate_id).affiliate(url, destination))


def test_the_link_follows_the_documented_format() -> None:
    link = build(PRODUCT, channel())
    assert link is not None
    assert link.program == "shopee"
    assert link.url == (
        "https://s.shopee.com.br/an_redir"
        "?origin_link=https%3A%2F%2Fshopee.com.br%2Fproduct%2F111%2F222"
        "&affiliate_id=10000000001&sub_id=hardware----"
    )


def test_building_a_link_opens_no_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("a link with an affiliate id is never requested")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    affiliator = ShopeeAffiliator(FAKE_ID)
    # Driven by hand: an event loop would open its own sockets.
    coroutine = affiliator.affiliate(PRODUCT, channel())
    with pytest.raises(StopIteration) as done:
        coroutine.send(None)
    assert done.value.value.url.startswith("https://s.shopee.com.br/an_redir?")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.kabum.com.br/produto/900002/water-cooler",
        "https://www.amazon.com.br/dp/B0EXAMPLE1",
        "https://shopee.com.br/user/voucher-wallet",  # not a product page
        "https://shopee.com.br/cart",
        "https://shopee.sg/product/111/222",  # another country's program
        "https://s.shopee.com.br/AbCdEf",  # somebody else's short link
    ],
)
def test_anything_but_a_shopee_brazil_product_is_left_alone(url: str) -> None:
    assert build(CanonicalUrl.parse(url), channel()) is None


@pytest.mark.parametrize("affiliate_id", [None, "", "   "])
def test_without_an_id_nothing_is_tagged_and_no_tag_is_required(affiliate_id: str | None) -> None:
    affiliator = ShopeeAffiliator(affiliate_id)
    affiliator.check_destinations([channel(None)])
    assert build(PRODUCT, channel(None), affiliate_id) is None


@pytest.mark.parametrize(
    "affiliate_id", ["an_123", "12 34", "123-4", "abc", "1&sub_id=x", "\u0661\u0662", "1" * 21]
)
def test_a_malformed_id_fails_at_load(affiliate_id: str) -> None:
    with pytest.raises(ValueError, match="SHOPEE_AFFILIATE_ID must be digits"):
        ShopeeAffiliator(affiliate_id)


def test_surrounding_spaces_in_the_id_are_ignored() -> None:
    link = build(PRODUCT, channel(), f" {FAKE_ID}\n")
    assert link is not None
    assert parse_qs(urlsplit(link.url).query)["affiliate_id"] == [FAKE_ID]


def test_the_factory_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SHOPEE_AFFILIATE_ID", raising=False)
    assert asyncio.run(shopee_affiliator().affiliate(PRODUCT, channel())) is None
    monkeypatch.setenv("SHOPEE_AFFILIATE_ID", FAKE_ID)
    assert asyncio.run(load_affiliator("shopee").affiliate(PRODUCT, channel())) is not None
    monkeypatch.setenv("SHOPEE_AFFILIATE_ID", "not-an-id")
    with pytest.raises(PluginError, match="SHOPEE_AFFILIATE_ID must be digits"):
        load_affiliator("shopee")


def test_with_an_id_every_third_party_destination_needs_a_tag() -> None:
    affiliator = ShopeeAffiliator(FAKE_ID)
    personal = Destination("radar", DestinationKind.PERSONAL, "terminal", "radar")
    affiliator.check_destinations([channel(), personal])
    with pytest.raises(ValueError, match=r"attribution_tag.*public-general"):
        affiliator.check_destinations([channel(), channel(None, "public-general")])
    with pytest.raises(ValueError, match="attribution_tag"):
        build(PRODUCT, channel(None))


def test_only_canonical_urls_are_accepted() -> None:
    with pytest.raises(TypeError, match="Canonical"):
        build(PRODUCT.value, channel())  # type: ignore[arg-type]


@pytest.mark.parametrize("tag", ["", "a-b", "Hardware", "a b", "a&b", "a_b", "x" * 51, 7])
def test_a_tag_is_lowercase_letters_and_digits(tag: object) -> None:
    with pytest.raises(ValueError, match="attribution_tag"):
        channel(tag)  # type: ignore[arg-type]
