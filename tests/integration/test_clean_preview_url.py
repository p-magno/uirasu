"""A link preview never opens a link that carries the affiliate id (ADR 0099), offline."""

from __future__ import annotations

import asyncio
import io
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.offer_outbox_publisher import outbox_line
from uirasu.adapters.shopee_affiliator import ShopeeAffiliator
from uirasu.adapters.terminal_publisher import TerminalPublisher, render
from uirasu.app.engine import Engine
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import AffiliateLink, AlertKind, Destination
from uirasu.domain.url import CanonicalUrl
from uirasu.ports.publisher import AlertMessage
from uirasu.ports.source import SourcePost

pytestmark = pytest.mark.integration

FAKE_ID = "10000000001"  # synthetic
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CLEAN = "https://shopee.com.br/product/111/222"


class Recording(TerminalPublisher):
    def __init__(self) -> None:
        super().__init__(io.StringIO())
        self.sent: list[AlertMessage] = []

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        self.sent.append(message)
        return await super().publish(destination, message)

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        self.sent.append(message)
        await super().edit(publication_id, message)


def run(affiliate_id: str | None, title: str, url: str = CLEAN) -> tuple[Engine, Recording]:
    publisher = Recording()
    engine = Engine(
        load_config(DEFAULT_CONFIG),
        {"terminal": publisher},
        InMemoryOfferRepository(),
        affiliator=ShopeeAffiliator(affiliate_id),
        clock=lambda: NOW,
    )
    raw = RawOffer(
        title=title, price="199,90", source="example", observed_at=NOW, url=url, store="shopee"
    )
    asyncio.run(engine.handle(SourcePost("example", "1", NOW, raw)))
    return engine, publisher


TITLES = ("Water Cooler 240mm ARGB", "Jogo grátis: Water Cooler Simulator")  # an alert, a perk


@pytest.mark.parametrize("title", TITLES)
def test_a_tagged_link_brings_the_clean_url_for_the_preview(title: str) -> None:
    _, publisher = run(FAKE_ID, title)
    assert publisher.sent
    for message in publisher.sent:
        assert message.link is not None
        assert FAKE_ID in message.link
        assert message.preview_url == CLEAN


def test_an_edit_keeps_the_clean_preview_url() -> None:
    engine, publisher = run(FAKE_ID, TITLES[0])
    publisher.sent.clear()
    assert asyncio.run(engine.add_details("example", "1", ("Resumo.",))) == 1
    (message,) = publisher.sent
    assert FAKE_ID in str(message.link)
    assert message.preview_url == CLEAN


@pytest.mark.parametrize("title", TITLES)
def test_a_link_too_long_reaches_no_destination(title: str) -> None:
    engine, publisher = run(FAKE_ID, title, url=f"{CLEAN}?unknown={'x' * 1000}")
    assert publisher.sent == []
    assert engine.notes == ["example/1: link too long for public-hardware, not published"]


def test_a_clean_url_too_long_for_the_preview_leaves_the_message_without_one() -> None:
    class Shortener(ShopeeAffiliator):
        async def affiliate(self, url: CanonicalUrl, destination: Destination) -> AffiliateLink:
            return AffiliateLink("https://s.shopee.com.br/abc", "shopee")

    publisher = Recording()
    engine = Engine(
        load_config(DEFAULT_CONFIG),
        {"terminal": publisher},
        InMemoryOfferRepository(),
        affiliator=Shortener(FAKE_ID),
        clock=lambda: NOW,
    )
    url = f"{CLEAN}?unknown={'x' * 1000}"
    raw = RawOffer(
        title=TITLES[0], price="199,90", source="example", observed_at=NOW, url=url, store="shopee"
    )
    asyncio.run(engine.handle(SourcePost("example", "1", NOW, raw)))
    (message,) = publisher.sent
    assert message.link == "https://s.shopee.com.br/abc"
    assert message.preview_url is None


def test_an_edit_whose_link_became_too_long_is_skipped() -> None:
    engine, publisher = run(None, TITLES[0], url=f"{CLEAN}?unknown={'x' * 900}")
    assert len(publisher.sent) == 1  # it fits without the affiliate part
    publisher.sent.clear()
    engine.affiliator = ShopeeAffiliator(FAKE_ID)
    assert asyncio.run(engine.add_details("example", "1", ("Resumo.",))) == 0
    assert publisher.sent == []


@pytest.mark.parametrize("title", TITLES)
def test_without_an_id_there_is_no_preview_url(title: str) -> None:
    _, publisher = run(None, title)
    assert publisher.sent
    for message in publisher.sent:
        assert message.link == CLEAN
        assert message.preview_url is None


def test_the_terminal_text_and_the_outbox_line_do_not_change() -> None:
    _, publisher = run(FAKE_ID, TITLES[0])
    message = publisher.sent[0]
    without = replace(message, preview_url=None)
    assert render(message) == render(without)
    written = {"publication_id": "p", "revision": 1, "destination_id": "d", "written_at": NOW}
    line = outbox_line(message, **written)
    assert line == outbox_line(without, **written)
    schema = json.loads(
        (Path(__file__).resolve().parents[2] / "schemas/offer-outbox/v1.schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert "preview_url" not in line
    assert set(line) == set(schema["required"])


@pytest.mark.parametrize(
    ("link", "preview"),
    [(None, CLEAN), (CLEAN, CLEAN), ("https://a.example/x", " ")],
)
def test_a_preview_url_that_protects_nothing_is_refused(link: str | None, preview: str) -> None:
    with pytest.raises(ValueError, match="preview_url"):
        AlertMessage(AlertKind.PROMOTION, "t", "R$ 1,00", link, preview_url=preview)
