"""Tests for verified Brazilian vertical retailers (Block 3 of the 20-channel audit)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from uirasu.domain.coupon import coupon_page, parse_coupons
from uirasu.domain.url import CanonicalUrl
from uirasu.formatting.formatter import Formatter

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("raw_url", "expected_retailer", "expected_id"),
    [
        (
            "https://www.epocacosmeticos.com.br/kit-reconstruction-shampoo-1l-129767/p?utm_source=x",
            "epocacosmeticos",
            "kit-reconstruction-shampoo-1l-129767",
        ),
        (
            "https://www.amobeleza.com.br/perfume-shakira-dream-feminino-80ml/p",
            "amobeleza",
            "perfume-shakira-dream-feminino-80ml",
        ),
        (
            "https://www.paguemenos.com.br/protetor-solar-neutrogena-sun-fresh-fps90-200ml/p",
            "paguemenos",
            "protetor-solar-neutrogena-sun-fresh-fps90-200ml",
        ),
        (
            "https://www.drogasil.com.br/oral-b-escova-de-dente-eletrica-io-series-4.html",
            "drogasil",
            "oral-b-escova-de-dente-eletrica-io-series-4",
        ),
        (
            "https://www.drogaraia.com.br/anthelios-protetor-solar-facial-airlicium-fps50-40g.html",
            "drogaraia",
            "anthelios-protetor-solar-facial-airlicium-fps50-40g",
        ),
        (
            "https://www.casasbahia.com.br/mesa-digitalizadora-multilaser-mx001/p/55056746",
            "casasbahia",
            "55056746",
        ),
        (
            "https://www.pontofrio.com.br/geladeira-brastemp-frost-free/p/55091234",
            "pontofrio",
            "55091234",
        ),
        (
            "https://www.extra.com.br/fritadeira-air-fryer-mondial/p/55084321",
            "extra",
            "55084321",
        ),
        (
            "https://store.vivo.com.br/ps5-console-sony-playstation-5-slim-1tb/p/22024878",
            "vivo",
            "22024878",
        ),
        (
            "https://br.store.asus.com/notebook-asus-tuf-gaming-a16-fa607nuq.html?utm_source=la",
            "asus",
            "notebook-asus-tuf-gaming-a16-fa607nuq",
        ),
        (
            "https://www.telhanorte.com.br/martelete-perfurador-rompedor-800w-wesco-1809989/p",
            "telhanorte",
            "martelete-perfurador-rompedor-800w-wesco-1809989",
        ),
        (
            "https://www.lojadomecanico.com.br/produto/624577/22/247/lavadora-alta-pressao-toyama",
            "lojadomecanico",
            "624577",
        ),
        (
            "https://www.nuuvem.com/br-pt/item/lego-marvel-super-heroes",
            "nuuvem",
            "lego-marvel-super-heroes",
        ),
    ],
)
def test_brazil_vertical_product_urls(
    raw_url: str, expected_retailer: str, expected_id: str
) -> None:
    parsed = CanonicalUrl.parse(raw_url)
    assert parsed.retailer == expected_retailer
    assert parsed.native_id == expected_id
    assert parsed.has_native_id
    assert "utm_source" not in parsed.value


@pytest.mark.parametrize(
    "non_product_url",
    [
        "https://www.drogasil.com.br/search?w=mascote+rexona",
        "https://www.drogaraia.com.br/sobre.html",
        "https://www.paguemenos.com.br/",
        "https://www.epocacosmeticos.com.br/perfumes",
        "https://www.nuuvem.com/br-en?utm_content=gift-card-store",
        "https://www.nuuvem.com/lp/pt/gta-6/",
        "https://www.casasbahia.com.br/telefones-celulares/b",
        "https://www.lojadomecanico.com.br/ofertas",
        "https://br.store.asus.com/ofertas.html",
    ],
)
def test_brazil_vertical_non_product_urls_have_no_native_id(non_product_url: str) -> None:
    parsed = CanonicalUrl.parse(non_product_url)
    assert parsed.retailer is not None
    assert parsed.native_id is None
    assert not parsed.has_native_id


@pytest.mark.parametrize(
    ("text", "expected_store", "expected_title"),
    [
        ("Cupom Época Cosméticos\n15% OFF: EPOCA15", "epocacosmeticos", "Cupom Época Cosméticos"),
        ("Cupom Drogasil\nR$ 25 OFF acima de R$ 150: SAUD25", "drogasil", "Cupom Drogasil"),
        ("Cupom Droga Raia\n10% OFF: RAIA10", "drogaraia", "Cupom Droga Raia"),
        ("Cupom Casas Bahia\nR$ 100 OFF: BAHIA100", "casasbahia", "Cupom Casas Bahia"),
        ("Cupom Loja do Mecânico\n10% OFF: OFICINA10", "lojadomecanico", "Cupom Loja do Mecânico"),
        ("Cupom Nuuvem\n10% OFF: GAMER10", "nuuvem", "Cupom Nuuvem"),
        ("Cupom Gigantec\n5% OFF: GIGA5", "gigantec", "Cupom Gigantec"),
        ("Cupom Shop Samsung\n10% OFF: GALAXY10", "shopsamsung", "Cupom Shop Samsung"),
        ("Cupom Motorola\n10% OFF: MOTO10", "motorola", "Cupom Motorola"),
    ],
)
def test_brazil_vertical_coupon_aliases(
    text: str, expected_store: str, expected_title: str
) -> None:
    (coupon,) = parse_coupons(text, posted_at=T0)
    assert coupon.store == expected_store
    assert coupon_page(coupon.store) is None
    assert Formatter().coupon(coupon, link=None).title == expected_title
