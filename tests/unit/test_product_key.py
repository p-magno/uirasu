"""Unit tests for cascading ProductKey resolution (ADR 0007)."""

from __future__ import annotations

import dataclasses

import pytest

from uirasu.domain.product_key import (
    ProductKey,
    ProductKeyError,
    ProductKeyKind,
    resolve_product_key,
    title_signature,
)
from uirasu.domain.url import CanonicalUrl


@pytest.mark.unit
class TestNativeIdIsPrimary:
    """The retailer native identifier wins whenever the Canonical URL carries one."""

    def test_amazon_asin_becomes_native_key(self) -> None:
        url = CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H?tag=someone-20")
        key = resolve_product_key(url=url, title="Placa de Vídeo RTX 4070 12GB")
        assert key == ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")
        assert str(key) == "native:amazon:B0BBWH1R8H"

    def test_identical_products_with_different_tracking_urls_share_the_key(self) -> None:
        first = CanonicalUrl.parse(
            "https://www.amazon.com.br/Placa-RTX-4070/dp/B0BBWH1R8H/ref=sr_1_1?utm_source=tg"
        )
        second = CanonicalUrl.parse(
            "https://amazon.com.br/gp/product/b0bbwh1r8h?tag=other-20&psc=1&fbclid=abc"
        )
        assert resolve_product_key(url=first, title="RTX 4070") == resolve_product_key(
            url=second, title="Completely different post title"
        )

    @pytest.mark.parametrize(
        ("raw_url", "expected"),
        [
            (
                "https://produto.mercadolivre.com.br/MLB-1234567890-ssd-1tb",
                "mercado_livre:MLB1234567890",
            ),
            ("https://shopee.com.br/ssd-nvme-i.123456.7891011", "shopee:123456.7891011"),
            ("https://www.kabum.com.br/produto/123456/ssd-1tb", "kabum:123456"),
        ],
    )
    def test_other_retailers_use_their_native_ids(self, raw_url: str, expected: str) -> None:
        key = resolve_product_key(url=CanonicalUrl.parse(raw_url), title=None)
        assert key == ProductKey(ProductKeyKind.NATIVE, expected)

    def test_url_without_native_id_falls_back_to_title(self) -> None:
        url = CanonicalUrl.parse("https://www.example.com/promo/ssd-1tb")
        key = resolve_product_key(url=url, title="SSD Kingston NV2 1TB")
        assert key.kind is ProductKeyKind.TITLE
        assert key.value == title_signature("SSD Kingston NV2 1TB")

    def test_no_url_falls_back_to_title(self) -> None:
        key = resolve_product_key(url=None, title="SSD Kingston NV2 1TB")
        assert key.kind is ProductKeyKind.TITLE


@pytest.mark.unit
class TestTitleSignature:
    """The fallback signature is deterministic and keeps model and capacity tokens apart."""

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("SSD Kingston NV2 500GB", "SSD Kingston NV2 1TB"),
            ("Placa de Vídeo RTX 4070", "Placa de Vídeo RTX 4070 Ti"),
            ("Placa de Vídeo RTX 4070 Ti", "Placa de Vídeo RTX 4070 Ti Super"),
            ("Memória 16GB DDR4 3200MHz", "Memória 16GB DDR4 3600MHz"),
            ("Memória Kit 2x8GB DDR4", "Memória 8GB DDR4"),
            ("iPhone 15 128GB", "iPhone 15 Pro 128GB"),
            ("Ryzen 5 5600", "Ryzen 5 5600X"),
            ("SSD 1TB", "SSD 1.5TB"),
            ('Monitor 24" 144Hz', 'Monitor 27" 144Hz'),
        ],
    )
    def test_distinct_tiers_and_capacities_never_collide(self, left: str, right: str) -> None:
        assert title_signature(left) != title_signature(right)

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("SSD Kingston NV2 1TB", "ssd kingston nv2 1 TB"),
            ("SSD Kingston NV2 1TB", "Kingston NV2 1TB SSD"),
            ("Placa de Vídeo RTX 4070", "PLACA DE VIDEO RTX 4070"),
            ("Memória 16 GB DDR4", "Memoria 16GB DDR4"),
            ("SSD 1,5 TB", "SSD 1.5TB"),
            ("Processador Intel Core i7-13700K", "Processador Intel Core i7 13700K"),
            ('Monitor 27" 144Hz', "Monitor 27 polegadas 144 Hz"),
            (
                "🔥 OFERTA!! SSD Kingston NV2 1TB - Frete Grátis",
                "SSD Kingston NV2 1TB",
            ),
            ("SSD Kingston NV2 1TB por R$ 349,90 (15% OFF)", "SSD Kingston NV2 1TB"),
            ("SSD Kingston NV2 1TB, de R$ 499 por R$ 349", "SSD Kingston NV2 1TB"),
            ("Monitor 27 inch 144Hz", "Monitor 27in 144Hz"),
        ],
    )
    def test_cosmetic_differences_resolve_to_the_same_signature(
        self, left: str, right: str
    ) -> None:
        assert title_signature(left) == title_signature(right)

    def test_signature_is_lowercase_ascii_tokens(self) -> None:
        assert title_signature("Placa de Vídeo GeForce RTX 4070 Ti 12GB") == (
            "12gb 4070 geforce placa rtx ti video"
        )

    def test_signature_is_idempotent(self) -> None:
        once = title_signature('Notebook Lenovo IdeaPad 5 Ryzen 7 16GB 512GB SSD 15,6"')
        assert title_signature(once) == once

    @pytest.mark.parametrize(
        "title", ["", "   ", "🔥🔥🔥", "Oferta! Promoção imperdível", "R$ 99,90"]
    )
    def test_titles_without_identity_are_rejected(self, title: str) -> None:
        with pytest.raises(ProductKeyError):
            title_signature(title)

    def test_non_string_title_is_rejected(self) -> None:
        with pytest.raises(ProductKeyError):
            title_signature(123)  # type: ignore[arg-type]


@pytest.mark.unit
class TestResolutionErrors:
    """A Product Key needs at least one identity source."""

    def test_nothing_to_resolve_raises(self) -> None:
        with pytest.raises(ProductKeyError):
            resolve_product_key(url=None, title=None)

    def test_url_without_native_id_and_no_title_raises(self) -> None:
        url = CanonicalUrl.parse("https://www.example.com/promo")
        with pytest.raises(ProductKeyError):
            resolve_product_key(url=url, title=None)


@pytest.mark.unit
class TestProductKeyValueObject:
    """ProductKey is an immutable, validated value object with an extensible precedence."""

    def test_is_frozen(self) -> None:
        key = ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")
        with pytest.raises(dataclasses.FrozenInstanceError):
            key.value = "other"  # type: ignore[misc]

    @pytest.mark.parametrize("value", ["", "  ", "with space", "tab\there", None, 7])
    def test_invalid_native_values_are_rejected(self, value: object) -> None:
        with pytest.raises(ProductKeyError):
            ProductKey(ProductKeyKind.NATIVE, value)  # type: ignore[arg-type]

    def test_native_value_must_be_namespaced_by_retailer(self) -> None:
        with pytest.raises(ProductKeyError):
            ProductKey(ProductKeyKind.NATIVE, "B0BBWH1R8H")

    def test_title_value_must_already_be_a_signature(self) -> None:
        with pytest.raises(ProductKeyError):
            ProductKey(ProductKeyKind.TITLE, "SSD Kingston NV2 1TB")

    def test_kind_must_be_a_product_key_kind(self) -> None:
        with pytest.raises(ProductKeyError):
            ProductKey("native", "amazon:B0BBWH1R8H")  # type: ignore[arg-type]

    def test_native_outranks_title(self) -> None:
        assert ProductKeyKind.NATIVE.precedence > ProductKeyKind.TITLE.precedence

    def test_extra_keys_with_higher_precedence_win(self) -> None:
        """Seam for v0.3.0 EAN/GTIN keys and curated aliases: the highest precedence wins."""
        url = CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H")
        title_key = ProductKey(ProductKeyKind.TITLE, title_signature("SSD Kingston NV2 1TB"))
        assert resolve_product_key(url=url, title=None, extra_keys=[title_key]).kind is (
            ProductKeyKind.NATIVE
        )
        assert resolve_product_key(url=None, title=None, extra_keys=[title_key]) == title_key


@pytest.mark.unit
def test_sorted_bare_number_and_unit_still_give_a_stable_signature() -> None:
    """Regression: sorting 'Mouse Logitech G 502' put '502 g' side by side.

    A second pass joined them into '502g', so the signature was not stable.
    """
    signature = title_signature("Mouse Logitech G 502")
    assert title_signature(signature) == signature
    assert ProductKey(ProductKeyKind.TITLE, signature).value == signature


@pytest.mark.unit
def test_promotional_phrases_are_removed_as_a_whole() -> None:
    assert title_signature("Black Friday: SSD Kingston NV2 1TB, menor preço!") == (
        title_signature("SSD Kingston NV2 1TB")
    )
    assert "black" in title_signature("Mouse Razer Black Edition")


@pytest.mark.unit
def test_extra_keys_must_be_product_keys() -> None:
    with pytest.raises(ProductKeyError):
        resolve_product_key(extra_keys=["amazon:B0BBWH1R8H"])  # type: ignore[list-item]
