"""Unit tests for cascading ProductKey resolution (ADR 0007)."""

from __future__ import annotations

import dataclasses
import time

import pytest

from uirasu.domain.product_key import (
    ProductKey,
    ProductKeyError,
    ProductKeyKind,
    is_title_signature,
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

    def test_signature_has_the_canonical_shape(self) -> None:
        signature = title_signature('Notebook Lenovo IdeaPad 5 Ryzen 7 16GB 512GB SSD 15,6"')
        assert signature == "15.6in 16gb 5 512gb 7 ideapad lenovo notebook ryzen ssd"
        assert is_title_signature(signature)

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

    def test_lower_precedence_extra_key_loses_to_the_url(self) -> None:
        url = CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H")
        title_key = ProductKey(ProductKeyKind.TITLE, title_signature("SSD Kingston NV2 1TB"))
        assert resolve_product_key(url=url, title=None, extra_keys=[title_key]).kind is (
            ProductKeyKind.NATIVE
        )
        assert resolve_product_key(url=None, title=None, extra_keys=[title_key]) == title_key

    def test_higher_precedence_extra_key_beats_the_title(self) -> None:
        """Seam for v0.3.0 EAN/GTIN keys and curated aliases: an extra key outranks the title."""
        alias = ProductKey(ProductKeyKind.NATIVE, "kabum:123456")
        resolved = resolve_product_key(url=None, title="SSD Kingston NV2 1TB", extra_keys=[alias])
        assert resolved == alias

    def test_ties_do_not_depend_on_iteration_order(self) -> None:
        url = CanonicalUrl.parse("https://www.kabum.com.br/produto/123456/ssd")
        aliases = [
            ProductKey(ProductKeyKind.NATIVE, "terabyte:999"),
            ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H"),
        ]
        expected = ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")
        assert resolve_product_key(url=url, extra_keys=aliases) == expected
        assert resolve_product_key(url=url, extra_keys=reversed(aliases)) == expected
        assert resolve_product_key(url=url, extra_keys=set(aliases)) == expected

    def test_url_must_be_a_canonical_url(self) -> None:
        with pytest.raises(ProductKeyError):
            resolve_product_key(url="https://www.amazon.com.br/dp/B0BBWH1R8H")  # type: ignore[arg-type]

    def test_native_value_with_trailing_newline_is_rejected(self) -> None:
        with pytest.raises(ProductKeyError):
            ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H\n")


@pytest.mark.unit
class TestNeonReviewRegressions:
    """Cases found in the PR #82 review: false duplicates poison price history."""

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("Teclado Mecânico Keychron 65%", "Teclado Mecânico Keychron 75%"),
            ("Chocolate 70%", "Chocolate 85%"),
            ("Cabo USB-A para USB-C 100W", "Cabo USB-C para USB-C 100W"),
            ("Cabo USB-C para USB-C 100W", "Cabo USB-C 100W"),
            ("AA USD 1GB", "AA USD 2GB"),
            ("SSD BRL 128 GB", "SSD BRL 129 GB"),
            ("CPU EUR 2,4GHz", "CPU EUR 2,5GHz"),
            ("iPhone 16 E", "iPhone 16"),
            ("Samsung Galaxy A 55", "Samsung Galaxy 55"),
            ("Livro Friday Black", "Livro"),
            ("Teclado Mecânico Keychron - 65%", "Teclado Mecânico Keychron - 75%"),
            ("Chocolate 70%-85%", "Chocolate 70%"),
        ],
    )
    def test_distinct_products_stay_apart(self, left: str, right: str) -> None:
        assert title_signature(left) != title_signature(right)

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("Teclado Keychron 65% com 15% OFF", "Teclado Keychron 65%"),
            ("Teclado Keychron 65% -15%", "Teclado Keychron 65%"),
            ("Teclado Keychron 65% (20% de desconto)", "Teclado Keychron 65%"),
            ("Intel Core™ i7-13700K", "Intel Core i7-13700K"),
            ("GeForce® RTX 4070", "GeForce RTX 4070"),
            ("SSD M.2 NVMe 1TB", "SSD M2 NVMe 1TB"),
            ("SSD 1TB 350 BRL", "SSD 1TB"),
            ("SSD 1TB BRL 350", "SSD 1TB"),
            ("Monitor 27″ 144Hz", 'Monitor 27" 144Hz'),
            ("Monitor 27” 144Hz", 'Monitor 27" 144Hz'),
            ("Teclado Keychron 65% (-15%)", "Teclado Keychron 65%"),
        ],
    )
    def test_same_product_gets_the_same_signature(self, left: str, right: str) -> None:
        assert title_signature(left) == title_signature(right)

    def test_percentage_is_kept_as_a_token(self) -> None:
        assert "65pct" in title_signature("Teclado Keychron 65%").split()

    def test_seven_in_one_is_not_seven_inches(self) -> None:
        assert "7in" not in title_signature("Hub USB-C 7 in 1").split()

    def test_sorting_never_joins_unrelated_tokens(self) -> None:
        """A single pass: 'G 502' stays two tokens even though sorting puts '502 g' together."""
        assert title_signature("Mouse Logitech G 502") == "502 g logitech mouse"
        assert title_signature("Reais 500") == "500 reais"

    def test_long_digit_runs_are_linear(self) -> None:
        start = time.perf_counter()
        title_signature("1" * 20_000 + " ssd")
        assert time.perf_counter() - start < 1.0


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


@pytest.mark.unit
@pytest.mark.parametrize(
    "value",
    ["", "b a", "a  b", " a", "a ", "Ab", "a.b", "1.", ".5", "1..2", "a-b", "x.5", "ç"],
)
def test_is_title_signature_rejects_other_shapes(value: str) -> None:
    assert not is_title_signature(value)
    with pytest.raises(ProductKeyError):
        ProductKey(ProductKeyKind.TITLE, value)


@pytest.mark.unit
def test_is_title_signature_is_fast_on_hostile_input() -> None:
    start = time.perf_counter()
    assert not is_title_signature("a" * 50_000 + "!")
    assert not is_title_signature(("a1." * 10_000) + "x")
    assert time.perf_counter() - start < 1.0


@pytest.mark.unit
def test_long_runs_of_blanks_between_number_and_unit_are_linear() -> None:
    start = time.perf_counter()
    assert title_signature("1" + " " * 50_000 + "tb") == "1tb"
    assert title_signature("2" + " " * 50_000 + "x") == "2 x"
    assert time.perf_counter() - start < 1.0


@pytest.mark.unit
def test_is_title_signature_rejects_non_strings() -> None:
    assert not is_title_signature(None)  # type: ignore[arg-type]


@pytest.mark.unit
class TestGtinLayer:
    """A valid GTIN unifies the same product across stores and outranks native IDs (#39)."""

    def test_gtin_outranks_native_and_title(self) -> None:
        assert ProductKeyKind.GTIN.precedence > ProductKeyKind.NATIVE.precedence

    def test_same_ean_in_two_stores_is_one_product(self) -> None:
        amazon = CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H")
        kabum = CanonicalUrl.parse("https://www.kabum.com.br/produto/123456/ssd-1tb")
        one = resolve_product_key(url=amazon, title="SSD Kingston NV2 1TB", gtin="7891000100103")
        other = resolve_product_key(url=kabum, title="Kingston NV2 1 TB", gtin="07891000100103")
        assert one == other == ProductKey(ProductKeyKind.GTIN, "07891000100103")
        without = resolve_product_key(url=kabum, title="Kingston NV2 1 TB")
        assert without == ProductKey(ProductKeyKind.NATIVE, "kabum:123456")

    @pytest.mark.parametrize("gtin", [7891000100103, b"7891000100103"])
    def test_gtin_must_be_text(self, gtin: object) -> None:
        with pytest.raises(ProductKeyError, match="gtin must be a str"):
            resolve_product_key(title="SSD", gtin=gtin)  # type: ignore[arg-type]

    @pytest.mark.parametrize("gtin", ["7891000100104", "2000000000008", "", "not a code"])
    def test_invalid_gtin_falls_back_to_native_id(self, gtin: str) -> None:
        amazon = CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H")
        key = resolve_product_key(url=amazon, title="SSD", gtin=gtin)
        assert key == ProductKey(ProductKeyKind.NATIVE, "amazon:B0BBWH1R8H")

    def test_invalid_gtin_falls_back_to_the_title(self) -> None:
        key = resolve_product_key(title="SSD Kingston NV2 1TB", gtin="123")
        assert key.kind is ProductKeyKind.TITLE

    @pytest.mark.parametrize("value", ["7891000100103", "07891000100104", "gtin:07891000100103"])
    def test_gtin_key_value_must_be_normalized(self, value: str) -> None:
        with pytest.raises(ProductKeyError, match="normalize_gtin"):
            ProductKey(ProductKeyKind.GTIN, value)

    def test_gtin_key_prints_with_its_kind(self) -> None:
        assert str(ProductKey(ProductKeyKind.GTIN, "07891000100103")) == "gtin:07891000100103"

    def test_error_names_every_layer(self) -> None:
        with pytest.raises(ProductKeyError, match="GTIN, retailer native ID, or title"):
            resolve_product_key(gtin="bad")


@pytest.mark.unit
class TestIssue241Regressions:
    """Cases from issue #241: distinct products must not share a title signature."""

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("Gift Card Steam R$ 50", "Gift Card Steam R$ 100"),
            ("Cartao Presente 50 reais", "Cartao Presente 100 reais"),
            ("Vale-presente Netflix R$ 35", "Vale-presente Netflix R$ 70"),
            ("Tenis Off-White", "Tenis White"),
            ("Nike Free Run", "Nike Run"),
            ("Adaptador HDMI para VGA", "Adaptador VGA para HDMI"),
            ("Cabo USB-C para USB-A", "Cabo USB-A para USB-C"),
            ("Adapter HDMI to VGA", "Adapter VGA to HDMI"),
            ("iPhone 15 BRL 4999", "iPhone 16 BRL 4999"),
            ("Gift Card Steam (por R$ 45) R$ 50", "Gift Card Steam (por R$ 45) R$ 100"),
            ("R$ 499 Off-White Tênis", "R$ 499 White Tênis"),
            ("Gift-Card Steam R$ 50", "Gift-Card Steam R$ 100"),
            (
                "Gift Card Steam por 45 BRL 10% OFF (R$ 50)",
                "Gift Card Steam por 45 BRL 10% OFF (R$ 100)",
            ),
            ("Gift Card Steam (por: R$ 45) R$ 50", "Gift Card Steam (por: R$ 45) R$ 100"),
            ("Gift Card Steam R$ \u0665\u0660", "Gift Card Steam R$ \u0661\u0660\u0660"),
        ],
    )
    def test_distinct_products_stay_apart(self, left: str, right: str) -> None:
        assert title_signature(left) != title_signature(right)

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("Monitor LG 27in por R$ 999", "Monitor LG 27in por R$ 899"),
            ("Gift Card Steam R$ 50 por R$ 47,90", "Gift Card Steam R$ 50 por R$ 45"),
            ("Gift Card Steam R$ 50", "Gift Card Steam R$50,00"),
            ("Cartão Presente 50 reais", "Cartao presente R$ 50"),
            ("Gift Card Steam R$ 1.000", "Gift Card Steam R$ 1000,00"),
            ("Tênis Nike Air R$ 50 OFF", "Tênis Nike Air"),
            ("Nike Run - Free Shipping", "Nike Run"),
            ("Adaptador HDMI para VGA", "HDMI Adaptador para VGA"),
            ("Adaptador HDMI para VGA, 1080p", "Adaptador 1080p HDMI, para VGA"),
            ("Capa para iPhone 15 preta", "Capa preta para iPhone 15"),
            ("Mouse sem fio para PC", "Mouse para PC sem fio"),
            ("Notebook Dell 8GB para estudo", "Notebook Dell para estudo 8GB"),
            ("Gift Card Steam R$ 50 por R$ 45", "Gift Card Steam por R$ 45 - R$ 50"),
            ("iPhone 15 BRL 4999", "iPhone 15 BRL 4299"),
            ("iPhone 15 BRL 4999", "iPhone 15"),
            ("Gift Card Steam (por R$ 45) R$ 50", "Gift Card Steam (por R$ 40) R$ 50"),
            ("SSD 1TB -15% OFF", "SSD 1TB"),
            ("Camiseta para corrida M", "Camiseta M para corrida"),
            (
                "Gift Card Steam por 45 BRL 10% OFF (R$ 50)",
                "Gift Card Steam por 40 BRL 10% OFF (R$ 50)",
            ),
            ("Gift Card Steam (por: R$ 45) R$ 50", "Gift Card Steam (por: R$ 40) R$ 50"),
            ("Gift Card Steam apenas R$ 45 - R$ 50", "Gift Card Steam apenas R$ 40 - R$ 50"),
            ("Memória \u0661\u0666GB DDR4", "Memória 16GB DDR4"),
        ],
    )
    def test_same_product_keeps_its_signature(self, left: str, right: str) -> None:
        assert title_signature(left) == title_signature(right)

    def test_gift_card_face_value_is_a_token(self) -> None:
        assert "50brl" in title_signature("Gift Card Steam R$ 50").split()

    def test_offer_price_is_not_a_token(self) -> None:
        assert title_signature("Monitor LG 27in por R$ 999") == "27in lg monitor"

    def test_direction_marks_its_target(self) -> None:
        assert title_signature("Adaptador HDMI para VGA") == "adaptador hdmi tovga"
        assert title_signature("Cabo USB-C para USB-A 1m") == "1m c cabo toa tousb usb"

    @pytest.mark.parametrize("letter", ["\u00de", "\u00d8", "\u00c6", "\u00d0", "\u0414"])
    @pytest.mark.parametrize("piece", ["TO{}", "{}TO", "PARA{}", "PRA{}"])
    def test_piece_of_a_longer_word_is_not_a_direction(self, letter: str, piece: str) -> None:
        word = piece.format(letter)
        assert title_signature(f"AA {word}") == title_signature(f"{word} AA")

    @pytest.mark.parametrize("written", ["to", "to:", "\U0001f525to", "to_", "to.", "to\u200b"])
    def test_punctuation_does_not_hide_a_direction_word(self, written: str) -> None:
        assert title_signature(f"HDMI {written} VGA") == "hdmi tovga"

    def test_pieces_of_longer_words_do_not_make_a_noise_phrase(self) -> None:
        assert title_signature("1GB black\u00de friday\u00de") == "1gb black friday"
        assert title_signature("1GB Black-Friday") == "1gb"

    def test_unicode_digit_runs_are_linear(self) -> None:
        start = time.perf_counter()
        title_signature("ssd r$ " + "\u0661" * 20_000)
        assert time.perf_counter() - start < 1.0

    def test_price_after_por_is_not_the_face_value(self) -> None:
        signature = title_signature("Gift Card Steam por R$ 45 (cartao 50 reais)").split()
        assert "50brl" in signature
        assert "45brl" not in signature

    def test_retailer_id_with_hyphen_falls_back_to_the_title(self) -> None:
        value = CanonicalUrl.parse("https://www.example.com/p/123").value
        url = CanonicalUrl(value=value, retailer="loja-x", native_id="123")
        key = resolve_product_key(url=url, title="SSD Kingston NV2 1TB")
        assert key == ProductKey(ProductKeyKind.TITLE, title_signature("SSD Kingston NV2 1TB"))

    def test_retailer_id_with_hyphen_and_no_title_has_no_key(self) -> None:
        value = CanonicalUrl.parse("https://www.example.com/p/123").value
        url = CanonicalUrl(value=value, retailer="loja-x", native_id="123")
        with pytest.raises(ProductKeyError, match="GTIN, retailer native ID, or title"):
            resolve_product_key(url=url, title=None)
