"""A feed item needs exactly one price (issue #49, ADR 0041)."""

from __future__ import annotations

import pytest

from uirasu.domain.money import MARKET_BR, MARKET_PT, MARKET_US
from uirasu.sources import rss_feed
from uirasu.sources.rss_feed import TitlePrice, title_price

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("title", "price"),
    [
        ("SSD Kingston NV2 1TB por R$ 299,90", "R$ 299,90"),
        ("SSD Kingston NV2 1TB R$299", "R$299"),
        ("Notebook Acer R$ 1.299,90.", "R$ 1.299,90"),
        ("(R$ 49,90) Mouse Logitech", "R$ 49,90"),
        ("Fone JBL R$ 149 no Pix com cupom CUPOM10", "R$ 149"),
        ("Fone JBL R$ 149 à vista, 30% off no app", "R$ 149"),
        ("Fone com desconto R$ 299", "R$ 299"),
        ("Fone R$ 299 desconto no Pix", "R$ 299"),
        ("Fone R$ 299 por tempo limitado", "R$ 299"),
    ],
)
def test_a_title_with_one_price_gives_it(title: str, price: str) -> None:
    assert title_price(title, MARKET_BR) == TitlePrice(price, None)


@pytest.mark.parametrize(
    ("title", "reason"),
    [
        ("SSD Kingston NV2 1TB", "no price"),
        ("SSD R$ 1.2.3", "no price"),
        ("de R$ 399 por R$ 299", "several prices"),
        ("SSD R$ 299 + frete R$ 15,00", "several prices"),
        ("Notebook 10x de R$ 299,90", "installment price"),
        ("Notebook em 12 x R$ 50,00", "installment price"),
        ("Notebook em 10X sem juros de R$ 299,90", "installment price"),
        ("Geladeira R$ 3.999 em parcelas", "installment price"),
        ("Fone R$ 299 em 10 vezes", "installment price"),
        ("Fone R$ 299 em até 10 vezes", "installment price"),
        ("R$ 299 12xR$ 30", "several prices"),
        ("Monitor 12xR$ 30", "installment price"),
        ("Monitor 12XR$30,00", "installment price"),
        ("Fone R$ 0,00", "zero price"),
        ("R$ 50 OFF no Fone", "discount amount"),
        ("Cupom R$ 20 off em compras acima", "discount amount"),
        ("Cupom de R$ 20 em compras na loja", "discount amount"),
        ("Fone com R$ 30 de desconto", "discount amount"),
        ("Fone com cashback de R$ 15", "discount amount"),
        ("Fone com desconto de R$ 30", "discount amount"),
        ("Streaming R$ 29,90/mês", "unit price"),
        ("Streaming R$ 29,90 / mês", "unit price"),
        ("Plano R$ 299 ao ano", "unit price"),
        ("Café R$ 49,90 por kg", "unit price"),
    ],
)
def test_other_titles_are_skipped_with_the_reason(title: str, reason: str) -> None:
    assert title_price(title, MARKET_BR) == TitlePrice(None, reason)


def test_prefix_and_suffix_markets() -> None:
    assert title_price("Kingston NV2 $49.99", MARKET_US) == TitlePrice("$49.99", None)
    assert title_price("SSD por R$ 299,90", MARKET_US) == TitlePrice(None, "no price")
    assert title_price("SSD Kingston 49,99 €", MARKET_PT) == TitlePrice("49,99 €", None)


def test_the_context_is_read_once_for_the_only_price(monkeypatch: pytest.MonkeyPatch) -> None:
    # A long title full of prices must stay linear: the context of a price is read only when
    # it is the only one, never once per price.
    calls: list[int] = []
    original = rss_feed._context

    def counting(title: str, start: int, end: int) -> str | None:
        calls.append(start)
        return original(title, start, end)

    monkeypatch.setattr(rss_feed, "_context", counting)
    assert title_price("R$ 1 " * 5000, MARKET_BR) == TitlePrice(None, "several prices")
    assert calls == []
    assert title_price("x " * 5000 + "R$ 299", MARKET_BR) == TitlePrice("R$ 299", None)
    assert calls == [10000]
