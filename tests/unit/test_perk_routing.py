"""Perks go straight to the general and related channels (ADRs 0051, 0053, 0058)."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.app.engine import Engine, MalformedPostError
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.classification import PerkKind, classify_perk
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import AlertKind, RoutingRule
from uirasu.ports.source import SourcePost

NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)


def deliver(
    title, price="", *, source="example", until=None, url="https://example.org/game?utm_source=demo"
):
    sent = {}

    class Publisher:
        async def publish(self, destination, message):
            assert destination.id not in sent
            sent[destination.id] = message
            return destination.id

    offers = InMemoryOfferRepository()
    engine = Engine(
        load_config(DEFAULT_CONFIG), {"terminal": Publisher()}, offers, clock=lambda: NOW
    )
    raw = RawOffer(title, price, source, NOW, url=url, valid_until=until)
    asyncio.run(engine.handle(SourcePost(source, "1", NOW, raw)))
    return sent, offers.get(source, "1")


@pytest.mark.parametrize(
    ("title", "label"),
    [
        ("Cupom do iFood", "Promoção no aplicativo"),
        ("Assinatura com desconto", "Benefício de assinatura"),
        ("JOGO GRATIS", "Jogo grátis"),
    ],
)
def test_unrelated_perk(title, label):
    sent, stored = deliver(title)
    assert stored is None
    assert list(sent) == ["public-general"]
    message = sent["public-general"]
    assert message.kind is AlertKind.PERK
    assert message.title == title
    assert message.price == label
    assert message.link == "https://example.org/game"


def test_hardware_perk_also_reaches_hardware():
    sent, stored = deliver("Teste gratuito para SSD", until=NOW + timedelta(hours=1))
    assert stored is None
    assert set(sent) == {"public-general", "public-hardware"}
    for message in sent.values():
        assert message.kind is AlertKind.PERK
        assert message.details == ("Válido até 18/12 às 10h00",)


def test_product_still_needs_a_great_deal_for_general():
    sent, stored = deliver("SSD com frete grátis", "200")
    assert stored is not None
    assert list(sent) == ["public-hardware"]
    assert sent["public-hardware"].kind is AlertKind.PROMOTION
    sent, _ = deliver("SSD bug", "200")
    assert "public-general" in sent


def test_perk_bypasses_only_the_great_deal_filter():
    rule = RoutingRule(MARKET_BR, "hardware", AlertKind.PERK, ("general",), great_deals_only=True)
    assert rule.matches(MARKET_BR, "hardware", AlertKind.PERK)
    assert not rule.matches(MARKET_BR, "other", AlertKind.PERK)
    assert not rule.matches(MARKET_BR, "hardware", AlertKind.PROMOTION, great_deal=True)
    assert deliver("Teste gratuito para SSD", source="curated-channel") == ({}, None)


def test_expired_or_missing_link():
    assert deliver("Cupom iFood", until=NOW) == ({}, None)
    with pytest.raises(MalformedPostError):
        deliver("Cupom iFood", url=None)


def test_classifier_uses_only_configured_whole_phrases():
    rules = {PerkKind.SUBSCRIPTION: ("trial",)}
    assert classify_perk("TRIAL!", rules) is PerkKind.SUBSCRIPTION
    assert classify_perk("industrial", rules) is None
    assert classify_perk("jogo grátis", rules) is None


def test_perk_is_published_once_per_dedup_window():
    sent = []
    clock = [NOW]

    class Publisher:
        async def publish(self, destination, message):
            sent.append(destination.id)
            return destination.id

    engine = Engine(
        load_config(DEFAULT_CONFIG),
        {"terminal": Publisher()},
        InMemoryOfferRepository(),
        clock=lambda: clock[0],
    )

    def post(source, post_id, url="https://example.org/game?utm_source=demo"):
        raw = RawOffer("Jogo grátis", "", source, clock[0], url=url)
        asyncio.run(engine.handle(SourcePost(source, post_id, clock[0], raw)))

    post("example", "1")
    post("example", "1")  # replayed post
    post("example", "2", url="https://example.org/game")  # same Perk, same canonical link
    assert sent == ["public-general"]
    post("example", "3", url="https://example.org/other-game")
    assert sent == ["public-general"] * 2
    clock[0] = NOW + engine.dedup_window + timedelta(seconds=1)
    post("example", "4")
    assert sent == ["public-general"] * 3


_WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=8)


@given(before=st.lists(_WORD, max_size=4), after=st.lists(_WORD, max_size=4))
def test_classifier_finds_a_signal_anywhere_in_any_case(before, after):
    title = " ".join([*before, "JOGO GRÁTIS!", *after])
    rules = {PerkKind.FREE_GAME: ("jogo gratis",)}
    assert classify_perk(title, rules) is PerkKind.FREE_GAME


@given(title=st.text(max_size=60))
def test_classifier_without_rules_never_matches(title):
    assert classify_perk(title, {}) is None
