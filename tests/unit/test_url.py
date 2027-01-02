"""Unit tests for CanonicalUrl value object and retailer native ID extraction."""

from __future__ import annotations

import dataclasses
import socket
from typing import Any

import pytest

from uirasu.domain.url import (
    CanonicalUrl,
    InvalidUrlError,
    canonicalize,
)


@pytest.mark.unit
class TestCanonicalUrlValidation:
    """Rejects malformed URLs, unsupported schemes, and broken invariants."""

    @pytest.mark.parametrize(
        "raw_url",
        [
            "",
            "   ",
            "not-a-url",
            "amazon.com.br/dp/B09V3KXJPB",
            "://example.com/item",
            "ftp://example.com/item",
            "javascript:alert(1)",
            "data:text/html,<h1>test</h1>",
            "file:///etc/passwd",
            "mailto:deals@example.com",
            "http://",
            "https://",
            "https:///dp/B09V3KXJPB",
            "https://localhost/item",
            "https://intranet/product/123",
            "https://.example.com/item",
            "https://example.com./item",
            "https://example..com/item",
            "https://-example.com/item",
            "https://example-.com/item",
            "https://example.123/item",
            "https://example.com:99999/item",
            "https://example.com:0/item",
            "https://example.com:abc/item",
            "https://user:pass@example.com/item",
            "https://user@example.com/item",
            "https://exa mple.com/item",
            "https://example.com/item with spaces",
            "https://example.com/item\nfoo",
            "https://example.com/item\tfoo",
            "https://example.com/item\x00foo",
            f"https://{'a.' * 130}com/item",
        ],
    )
    def test_rejects_invalid_or_unsupported_urls(self, raw_url: str) -> None:
        with pytest.raises(InvalidUrlError):
            CanonicalUrl.parse(raw_url)

    def test_rejects_non_string_input(self) -> None:
        bad_input: Any = 12345
        with pytest.raises(InvalidUrlError):
            CanonicalUrl.parse(bad_input)

    def test_direct_constructor_rejects_non_canonical_value(self) -> None:
        with pytest.raises(InvalidUrlError):
            CanonicalUrl(value="https://example.com/item?utm_source=telegram")

    def test_direct_constructor_rejects_uppercase_host(self) -> None:
        with pytest.raises(InvalidUrlError):
            CanonicalUrl(value="https://EXAMPLE.COM/item")

    def test_direct_constructor_rejects_native_id_without_retailer(self) -> None:
        with pytest.raises(ValueError, match="retailer"):
            CanonicalUrl(value="https://example.com/item", retailer=None, native_id="123")

    def test_direct_constructor_rejects_empty_retailer(self) -> None:
        with pytest.raises(ValueError, match="retailer"):
            CanonicalUrl(value="https://example.com/item", retailer="", native_id=None)

    def test_direct_constructor_rejects_uppercase_retailer(self) -> None:
        with pytest.raises(ValueError, match="retailer"):
            CanonicalUrl(value="https://example.com/item", retailer="Amazon", native_id=None)

    def test_direct_constructor_rejects_empty_native_id(self) -> None:
        with pytest.raises(ValueError, match="native_id"):
            CanonicalUrl(value="https://example.com/item", retailer="amazon", native_id="")

    def test_direct_constructor_rejects_whitespace_in_native_id(self) -> None:
        with pytest.raises(ValueError, match="native_id"):
            CanonicalUrl(
                value="https://example.com/item",
                retailer="amazon",
                native_id="B09 V3K",
            )


@pytest.mark.unit
class TestCanonicalUrlNormalization:
    """Normalizes scheme, host, port, path, query order, and strips tracking/affiliate params."""

    def test_normalizes_scheme_host_default_ports_and_whitespace(self) -> None:
        https_url = CanonicalUrl.parse("  HTTPS://Example.COM:443/products/gpu/  ")
        assert https_url.value == "https://example.com/products/gpu"
        assert https_url.scheme == "https"
        assert https_url.host == "example.com"
        assert https_url.path == "/products/gpu"

        http_url = CanonicalUrl.parse("HTTP://Example.COM:80/")
        assert http_url.value == "http://example.com"
        assert http_url.scheme == "http"
        assert http_url.host == "example.com"
        assert http_url.path == ""

    def test_preserves_non_default_ports(self) -> None:
        url = CanonicalUrl.parse("https://store.example.com:8443/item/42/")
        assert url.value == "https://store.example.com:8443/item/42"
        assert url.host == "store.example.com"

    def test_collapses_duplicate_slashes_in_path(self) -> None:
        url = CanonicalUrl.parse("https://example.com//catalog///items//42/")
        assert url.value == "https://example.com/catalog/items/42"

    def test_strips_fragment(self) -> None:
        url = CanonicalUrl.parse("https://example.com/product/42#reviews-section")
        assert url.value == "https://example.com/product/42"

    def test_strips_tracking_and_third_party_affiliate_params(self) -> None:
        raw = (
            "https://example.com/product"
            "?utm_source=telegram"
            "&UTM_MEDIUM=cpc"
            "&utm_campaign=blackfriday"
            "&ref=nav_bar"
            "&ref_=pd_gw"
            "&fbclid=IwAR12345"
            "&gclid=Cj0KCQ"
            "&gbraid=abc"
            "&wbraid=def"
            "&msclkid=ghi"
            "&ttclid=jkl"
            "&tag=otheraff-20"
            "&promoter_id=99999"
            "&awinmid=17729"
            "&awinaffid=123456"
            "&awc=17729_12345_abcdef"
            "&aff_fcid=xyz"
            "&af_siteid=shop1"
            "&matt_tool=12345"
            "&spm=a2g0o.detail.0.0"
            "&color=black"
            "&sku=9911"
        )
        canonical = CanonicalUrl.parse(raw)
        assert canonical.value == "https://example.com/product?color=black&sku=9911"
        assert canonical.retailer is None
        assert canonical.native_id is None
        assert canonical.has_native_id is False
        assert canonical.native_key is None

    def test_sorts_and_deduplicates_preserved_query_params(self) -> None:
        first = CanonicalUrl.parse("https://example.com/search?z=1&a=2&a=2&m=3")
        second = CanonicalUrl.parse("https://example.com/search?m=3&z=1&a=2")
        assert first == second
        assert first.value == "https://example.com/search?a=2&m=3&z=1"

    def test_preserves_distinct_values_for_repeated_param_key(self) -> None:
        url = CanonicalUrl.parse("https://example.com/search?filter=ssd&filter=nvme")
        assert url.value == "https://example.com/search?filter=nvme&filter=ssd"

    def test_normalizes_query_space_encoding_consistently(self) -> None:
        plus_encoded = CanonicalUrl.parse("https://example.com/search?q=ssd+1tb")
        pct_encoded = CanonicalUrl.parse("https://example.com/search?q=ssd%201tb")
        assert plus_encoded == pct_encoded
        assert plus_encoded.value == "https://example.com/search?q=ssd%201tb"

    def test_accepts_punycode_tld(self) -> None:
        url = CanonicalUrl.parse("https://shop.xn--p1ai/item/1")
        assert url.value == "https://shop.xn--p1ai/item/1"
        assert url.host == "shop.xn--p1ai"

    def test_canonicalize_helper_accepts_string_and_canonical_url(self) -> None:
        first = canonicalize("https://example.com/item?utm_source=x&id=7")
        second = canonicalize(first)
        assert first == second
        assert str(first) == "https://example.com/item?id=7"

    def test_value_object_is_frozen_and_hashable(self) -> None:
        url = CanonicalUrl.parse("https://example.com/item/1")
        assert dataclasses.is_dataclass(url)
        with pytest.raises(dataclasses.FrozenInstanceError):
            url.value = "https://other.com"  # type: ignore[misc]
        assert len({url, CanonicalUrl.parse("https://EXAMPLE.COM/item/1/")}) == 1


@pytest.mark.unit
class TestRetailerNativeIdExtraction:
    """Extracts retailer identifiers deterministically with zero network I/O."""

    @pytest.mark.parametrize(
        ("raw_url", "expected_url", "expected_asin"),
        [
            (
                "https://www.amazon.com.br/SSD-Kingston-NV2-1TB/dp/B0BBWH1R8H/ref=sr_1_1"
                "?tag=someone-20&utm_source=telegram&qid=1700000000&sr=8-1",
                "https://www.amazon.com.br/dp/B0BBWH1R8H",
                "B0BBWH1R8H",
            ),
            (
                "https://www.amazon.com/gp/product/b09v3kxjpb/ref=ox_sc_act_title_1?psc=1&th=1",
                "https://www.amazon.com/dp/B09V3KXJPB",
                "B09V3KXJPB",
            ),
            (
                "https://www.amazon.co.uk/gp/aw/d/B08N5WRWNW?linkCode=ll1&tag=ukaff-21",
                "https://www.amazon.co.uk/dp/B08N5WRWNW",
                "B08N5WRWNW",
            ),
            (
                "https://amazon.de/o/ASIN/8550801488?ascsubtag=abc",
                "https://amazon.de/dp/8550801488",
                "8550801488",
            ),
            (
                "https://www.amazon.es/exec/obidos/ASIN/B0CHX2F5QT/ref=nosim",
                "https://www.amazon.es/dp/B0CHX2F5QT",
                "B0CHX2F5QT",
            ),
        ],
    )
    def test_extracts_amazon_asin_and_canonicalizes_path(
        self,
        raw_url: str,
        expected_url: str,
        expected_asin: str,
    ) -> None:
        canonical = CanonicalUrl.parse(raw_url)
        assert canonical.value == expected_url
        assert canonical.retailer == "amazon"
        assert canonical.native_id == expected_asin
        assert canonical.has_native_id is True
        assert canonical.native_key == f"amazon:{expected_asin}"

    def test_amazon_non_product_page_keeps_retailer_without_native_id(self) -> None:
        canonical = CanonicalUrl.parse(
            "https://www.amazon.com.br/gp/goldbox/ref=nav_cs_gb?tag=aff-20"
        )
        assert canonical.value == "https://www.amazon.com.br/gp/goldbox"
        assert canonical.retailer == "amazon"
        assert canonical.native_id is None
        assert canonical.has_native_id is False
        assert canonical.native_key is None

    @pytest.mark.parametrize(
        ("raw_url", "expected_id"),
        [
            (
                "https://produto.mercadolivre.com.br/MLB-3456789012-ssd-kingston-1tb-_JM"
                "?matt_tool=12345&utm_source=whatsapp#polycard_client=search-nordic",
                "MLB3456789012",
            ),
            (
                "https://www.mercadolivre.com.br/apple-iphone-15-128-gb-preto/p/MLB27172652"
                "?pdp_filters=official_store:123&tracking_id=abc-123&deal_print_id=xyz",
                "MLB27172652",
            ),
            (
                "https://articulo.mercadolibre.com.ar/MLA-1402938475-monitor-27-_JM?utm_medium=cpc",
                "MLA1402938475",
            ),
            (
                "https://www.mercadolibre.com.mx/consola-switch/p/MLM19827364?matt_word=promo",
                "MLM19827364",
            ),
            (
                "https://www.mercadolivre.com.br/up/MLBU123456789?utm_source=ig",
                "MLBU123456789",
            ),
        ],
    )
    def test_extracts_mercado_livre_native_id(self, raw_url: str, expected_id: str) -> None:
        canonical = CanonicalUrl.parse(raw_url)
        assert canonical.retailer == "mercado_livre"
        assert canonical.native_id == expected_id
        assert canonical.native_key == f"mercado_livre:{expected_id}"
        assert "#" not in canonical.value
        assert "matt_tool" not in canonical.value
        assert "tracking_id" not in canonical.value

    def test_shopee_product_link_loses_the_signature_of_the_ad(self) -> None:
        """Shopee short links may land with a ``gads_t_sig`` of 500+ characters."""
        product = "https://shopee.com.br/Box-360-Cartas-i.111222333.44455566677"
        canonical = CanonicalUrl.parse(f"{product}?gads_t_sig={'g' * 522}&utm_medium=affiliates")
        assert canonical.value == product

    @pytest.mark.parametrize(
        "raw_url",
        [
            "https://shopee.com.br/opaanlp/123456/987654",
            "https://shopee.com.br/opaanlp/123456/987654"
            "?__mobile__=1&extraParams=%7B%22x%22%3A1%7D&mmp_pid=an_123"
            "&utm_medium=affiliates&utm_source=an_123&uls_trackid=abc",
            "https://shopee.com.br/opaanlp/123456/987654/",
            "HTTPS://SHOPEE.COM.BR/OPAANLP/123456/987654?UTM_SOURCE=an_1",
            "https://shopee.com.br//opaanlp//123456//987654",
        ],
    )
    def test_shopee_affiliate_landing_is_the_product_link(self, raw_url: str) -> None:
        """s.shopee.com.br short links land on /opaanlp/<shop>/<item>."""
        canonical = CanonicalUrl.parse(raw_url)
        product = CanonicalUrl.parse("https://shopee.com.br/product/123456/987654")
        assert canonical.retailer == "shopee"
        assert canonical.native_id == "123456.987654"
        assert canonical == product
        assert canonical.value == "https://shopee.com.br/product/123456/987654"

    @pytest.mark.parametrize(
        "raw_url",
        [
            "https://shopee.com.br/opaanlp/123456",
            "https://shopee.com.br/opaanlp/",
            "https://shopee.com.br/opaanlp/abc/987654",
            "https://shopee.com.br/opaanlp/123456/98765x",
            "https://shopee.com.br/opaanlp/-1/987654",
            "https://shopee.com.br/opaanlp/123456/987654/extra",
            "https://shopee.com.br/opaanlp/\u0661\u0662/987654",
            "https://shopee.com.br/x/opaanlp/123456/987654",
            "https://shopee.com.br/opaanlpx/123456/987654",
        ],
    )
    def test_shopee_affiliate_landing_needs_two_ascii_ids(self, raw_url: str) -> None:
        canonical = CanonicalUrl.parse(raw_url)
        assert canonical.retailer == "shopee"
        assert canonical.native_id is None

    def test_shopee_shortener_is_not_a_product_even_with_a_landing_path(self) -> None:
        raw = "https://s.shopee.com.br/opaanlp/1/2?next=abc"
        canonical = CanonicalUrl.parse(raw)
        assert canonical.native_id is None
        assert canonical.value == raw

    def test_shopee_affiliate_landing_on_another_host_is_not_shopee(self) -> None:
        canonical = CanonicalUrl.parse("https://notshopee.com.br/opaanlp/1/2")
        assert canonical.retailer is None
        assert canonical.native_id is None

    @pytest.mark.parametrize(
        ("raw_url", "expected_id"),
        [
            (
                "https://shopee.com.br/Fone-Bluetooth-TWS-i.12345678.9876543210"
                "?sp_atk=abcdef&xptdk=12345&af_siteid=partner1&utm_source=aff",
                "12345678.9876543210",
            ),
            (
                "https://shopee.com.br/product/55667788/1122334455?uls_trackid=xyz&smtt=0.0.9",
                "55667788.1122334455",
            ),
            (
                "https://shopee.sg/Mechanical-Keyboard-i.998877.66554433?mmp_pid=an_123",
                "998877.66554433",
            ),
        ],
    )
    def test_extracts_shopee_shop_and_item_id(self, raw_url: str, expected_id: str) -> None:
        canonical = CanonicalUrl.parse(raw_url)
        assert canonical.retailer == "shopee"
        assert canonical.native_id == expected_id
        assert canonical.native_key == f"shopee:{expected_id}"
        assert "sp_atk" not in canonical.value
        assert "af_siteid" not in canonical.value

    @pytest.mark.parametrize(
        ("raw_url", "expected_id"),
        [
            (
                "https://pt.aliexpress.com/item/1005006123456789.html"
                "?spm=a2g0o.productlist&aff_fcid=abc&aff_platform=portals&pdp_npi=4%40dis",
                "1005006123456789",
            ),
            (
                "https://www.aliexpress.com/i/1005007777888899.html?utm_campaign=deal",
                "1005007777888899",
            ),
        ],
    )
    def test_extracts_aliexpress_item_id(self, raw_url: str, expected_id: str) -> None:
        canonical = CanonicalUrl.parse(raw_url)
        assert canonical.retailer == "aliexpress"
        assert canonical.native_id == expected_id
        assert canonical.value.endswith(f"/{expected_id}.html")

    def test_extracts_kabum_product_id(self) -> None:
        canonical = CanonicalUrl.parse(
            "https://www.kabum.com.br/produto/472908/placa-de-video-rtx-4060"
            "?awc=17729_123_abc&utm_source=AWIN&utm_medium=AFILIADOS"
        )
        assert canonical.retailer == "kabum"
        assert canonical.native_id == "472908"
        assert canonical.value == "https://www.kabum.com.br/produto/472908/placa-de-video-rtx-4060"

    @pytest.mark.parametrize(
        ("raw_url", "expected_id"),
        [
            (
                "https://www.magazineluiza.com.br/smartphone-xyz/p/237184100/te/smrt/"
                "?promoter_id=1234&partner_id=5678&utm_source=google",
                "237184100",
            ),
            (
                "https://www.magazinevoce.com.br/magazinepartner/notebook-abc/p/JF82K19AB0/in/note/"
                "?utm_medium=social",
                "jf82k19ab0",
            ),
        ],
    )
    def test_extracts_magalu_product_id(self, raw_url: str, expected_id: str) -> None:
        canonical = CanonicalUrl.parse(raw_url)
        assert canonical.retailer == "magalu"
        assert canonical.native_id == expected_id
        assert "promoter_id" not in canonical.value
        assert "partner_id" not in canonical.value

    def test_extracts_terabyte_product_id(self) -> None:
        canonical = CanonicalUrl.parse(
            "https://www.terabyteshop.com.br/produto/25401/placa-de-video-rtx-4070"
            "?p=12345&utm_source=awin&awinmid=999"
        )
        assert canonical.retailer == "terabyte"
        assert canonical.native_id == "25401"
        assert "awinmid" not in canonical.value
        # p= is the Terabyte partner id (another channel's commission); ts= is its click timestamp
        assert (
            canonical.value
            == "https://www.terabyteshop.com.br/produto/25401/placa-de-video-rtx-4070"
        )

    def test_extracts_pichau_product_slug(self) -> None:
        canonical = CanonicalUrl.parse(
            "https://www.pichau.com.br/controle-gamer-tgt-ac130-pc-ps3-tgt-ac130?utm_source=tg"
        )
        assert canonical.retailer == "pichau"
        assert canonical.native_id == "controle-gamer-tgt-ac130-pc-ps3-tgt-ac130"
        assert (
            canonical.value == "https://www.pichau.com.br/controle-gamer-tgt-ac130-pc-ps3-tgt-ac130"
        )

    @pytest.mark.parametrize(
        "path",
        [
            "/hardware/placa-de-video",
            "/monitores",
            "/",
            "/promocao-de-natal",
            "/promocao-de-black-friday",
            "/politica-de-trocas-e-devolucoes",
            "/kit-upgrade-pichau-gamer",
        ],
    )
    def test_pichau_category_pages_have_no_product_id(self, path: str) -> None:
        canonical = CanonicalUrl.parse(f"https://www.pichau.com.br{path}")
        assert canonical.retailer == "pichau"
        assert canonical.native_id is None

    def test_pichau_subdomains_are_never_product_pages(self) -> None:
        canonical = CanonicalUrl.parse("https://blog.pichau.com.br/como-montar-pc-gamer-2026-guia")
        assert canonical.native_id is None

    def test_p_is_kept_outside_terabyte(self) -> None:
        canonical = CanonicalUrl.parse("https://example.com/list?p=2")
        assert canonical.value == "https://example.com/list?p=2"

    def test_terabyte_drops_the_partner_click_timestamp(self) -> None:
        canonical = CanonicalUrl.parse(
            "https://www.terabyteshop.com.br/produto/38270/rx-9060?p=21011&ts=1797280540"
        )
        assert canonical.value == "https://www.terabyteshop.com.br/produto/38270/rx-9060"

    @pytest.mark.parametrize(
        ("raw_url", "expected_retailer", "expected_id"),
        [
            (
                "https://www.nike.com.br/tenis-nike-air-force-1-07-se-025814.html?cor=55&utm_source=tg",
                "nike",
                "025814",
            ),
            (
                "https://www.nike.com.br/air-force-1-07-lv8-097902.html",
                "nike",
                "097902",
            ),
            (
                "https://www.adidas.com.br/tenis-superstar/EG4958.html?utm_medium=aff",
                "adidas",
                "EG4958",
            ),
            (
                "https://www.adidas.com.br/tenis-samba-og/b75806.html",
                "adidas",
                "B75806",
            ),
            (
                "https://www.netshoes.com.br/p/tenis-nike-air-max-nuaxis-masculino-preto-JD8-8411-006"
                "?a=&utm_source=lapromotion&campaign=afil_rakuten",
                "netshoes",
                "JD8-8411-006",
            ),
            (
                "https://www.netshoes.com.br/p/tenis-adidas-latin-run-3-0-unissex-vinho+bege-FBA-86EX-946"
                "?campaign=afil_rakuten",
                "netshoes",
                "FBA-86EX-946",
            ),
            (
                "https://www.zattini.com.br/p/tenis-casual-couro-branco-D22-4501-014?campaign=afil&a=1",
                "zattini",
                "D22-4501-014",
            ),
            (
                "https://www.centauro.com.br/tenis-nike-air-force-1-07-masculino-957636.html?utm_source=ig",
                "centauro",
                "957636",
            ),
            (
                "https://www.centauro.com.br/tenis-corrida-masculino-M0X9B2.html",
                "centauro",
                "m0x9b2",
            ),
            (
                "https://www.dafiti.com.br/Tenis-Nike-Air-Force-1-Branco-12345678.html?utm_campaign=aff",
                "dafiti",
                "12345678",
            ),
            (
                "https://www.gigantec.com.br/processador-amd-ryzen-5-5600-am4.html?srsltid=abc&utm_source=awin",
                "gigantec",
                "processador-amd-ryzen-5-5600-am4",
            ),
            (
                "https://shop.samsung.com/br/galaxy-s25-ultra-512gb/p?awc=1234_5678&utm_medium=aff",
                "shopsamsung",
                "galaxy-s25-ultra-512gb",
            ),
            (
                "https://shop.samsung.com/br/geladeira-samsung-evolution-rt46-460l-/p",
                "shopsamsung",
                "geladeira-samsung-evolution-rt46-460l-",
            ),
            (
                "https://www.motorola.com.br/smartphone-moto-g85-5g-256gb/p?utm_campaign=awin",
                "motorola",
                "smartphone-moto-g85-5g-256gb",
            ),
        ],
    )
    def test_extracts_fashion_retailer_native_ids(
        self, raw_url: str, expected_retailer: str, expected_id: str
    ) -> None:
        canonical = CanonicalUrl.parse(raw_url)
        assert canonical.retailer == expected_retailer
        assert canonical.native_id == expected_id
        assert canonical.native_key == f"{expected_retailer}:{expected_id}"
        assert "utm_" not in canonical.value
        assert "campaign=" not in canonical.value
        assert "a=" not in canonical.value

    def test_nike_keeps_color_variant_param(self) -> None:
        canonical = CanonicalUrl.parse(
            "https://www.nike.com.br/tenis-nike-air-force-1-07-se-025814.html?cor=55&utm_source=tg"
        )
        assert (
            canonical.value
            == "https://www.nike.com.br/tenis-nike-air-force-1-07-se-025814.html?cor=55"
        )

    @pytest.mark.parametrize(
        ("raw_url", "expected_retailer"),
        [
            ("https://www.mercadolivre.com.br/ofertas?utm_source=web", "mercado_livre"),
            ("https://shopee.com.br/flash_sale?sp_atk=abc", "shopee"),
            ("https://pt.aliexpress.com/category/100003109.html?spm=a2g0o", "aliexpress"),
            ("https://www.kabum.com.br/hardware?utm_medium=cpc", "kabum"),
            ("https://www.magazineluiza.com.br/celulares-e-smartphones/l/te/", "magalu"),
            ("https://www.terabyteshop.com.br/hardware/placas-de-video", "terabyte"),
            ("https://www.nike.com.br/calcados/tenis", "nike"),
            ("https://www.nike.com.br/promocao.html", "nike"),
            ("https://www.nike.com.br/promocao-de-natal.html", "nike"),
            ("https://www.adidas.com.br/calcados-homens", "adidas"),
            ("https://www.adidas.com.br/calcados/homens.html", "adidas"),
            ("https://www.netshoes.com.br/lst/tenis-nike", "netshoes"),
            ("https://www.netshoes.com.br/p/tenis-nike-air-force-1-masculino", "netshoes"),
            ("https://www.netshoes.com.br/p/tenis-nike-ab+-1234-006", "netshoes"),
            ("https://www.netshoes.com.br/p/tenis-casual-sem-codigo-abc-defg-hij", "netshoes"),
            ("https://www.zattini.com.br/f/nike/tenis", "zattini"),
            ("https://www.centauro.com.br/esportes/corrida", "centauro"),
            ("https://www.centauro.com.br/tenis-masculino-abcdef.html", "centauro"),
            ("https://www.dafiti.com.br/calcados-masculinos/tenis/", "dafiti"),
            ("https://www.gigantec.com.br/pecas-e-hardware/placa-de-video.html", "gigantec"),
            ("https://www.gigantec.com.br/hardware.html", "gigantec"),
            ("https://www.gigantec.com.br/sobre-nos.html", "gigantec"),
            ("https://shop.samsung.com/br/mobile/smartphone", "shopsamsung"),
            ("https://shop.samsung.com/br/mobile", "shopsamsung"),
            ("https://shop.samsung.com/br/ab/p", "shopsamsung"),
            ("https://shop.samsung.com/br/%2e%2e/p", "shopsamsung"),
            ("https://shop.samsung.com/br/.../p", "shopsamsung"),
            ("https://shop.samsung.com/br/---/p", "shopsamsung"),
            ("https://shop.samsung.com/brasil/galaxy-s25/p", "shopsamsung"),
            ("https://shop.samsung.com/ar/galaxy-s25-ultra-512gb/p", "shopsamsung"),
            ("https://shop.samsung.com/us/galaxy-s25-ultra-512gb/p", "shopsamsung"),
            ("https://shop.samsung.com/galaxy-s25/p", "shopsamsung"),
            ("https://www.motorola.com.br/smartphones", "motorola"),
            ("https://www.motorola.com.br/smartphones/motorola-edge", "motorola"),
            ("https://www.motorola.com.br/ab/p", "motorola"),
            ("https://www.motorola.com.br/%2e%2e/p", "motorola"),
            ("https://www.motorola.com.br/.../p", "motorola"),
            ("https://www.motorola.com.br/---/p", "motorola"),
        ],
    )
    def test_recognized_retailer_non_product_pages_have_no_native_id(
        self,
        raw_url: str,
        expected_retailer: str,
    ) -> None:
        canonical = CanonicalUrl.parse(raw_url)
        assert canonical.retailer == expected_retailer
        assert canonical.native_id is None
        assert canonical.has_native_id is False
        assert canonical.native_key is None

    @pytest.mark.parametrize(
        "spoofed_url",
        [
            "https://amazon.com.br.evil.com/dp/B09V3KXJPB",
            "https://fakeamazon.com.br/dp/B09V3KXJPB",
            "https://mercadolivre.com.br.phish.net/p/MLB27172652",
            "https://notshopee.com.br/item-i.12345.67890",
            "https://kabum.com.br.attacker.org/produto/472908",
            "https://gigantec.com.br.attacker.org/processador-amd-ryzen-5-5600-am4.html",
            "https://shop.samsung.com.attacker.org/br/galaxy-s25-ultra/p",
            "https://motorola.com.br.attacker.org/smartphone-moto-g85-5g/p",
        ],
    )
    def test_does_not_misidentify_spoofed_retailer_domains(self, spoofed_url: str) -> None:
        canonical = CanonicalUrl.parse(spoofed_url)
        assert canonical.retailer is None
        assert canonical.native_id is None

    def test_canonicalization_makes_zero_network_calls(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def _forbid_network(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("CanonicalUrl must never perform network I/O")

        monkeypatch.setattr(socket, "socket", _forbid_network)
        monkeypatch.setattr(socket, "getaddrinfo", _forbid_network)

        canonical = CanonicalUrl.parse(
            "https://www.amazon.com.br/Some-Item/dp/B0BBWH1R8H/ref=sr_1_1?tag=test-20"
        )
        assert canonical.native_key == "amazon:B0BBWH1R8H"
