"""Facts only: a source's wording and photos never reach a message (ADR 0044, ADR 0109, #137).

Every test compares what goes out for a plain post with what goes out for the same facts plus
source material (post text, photo address, comments, free-form fields). They must be equal, on
every path of the engine that publishes or edits. All data here is invented.

``title``, ``coupon`` and ``store`` of a ``RawOffer`` are the facts themselves: choosing what goes
in them belongs to the Source (ADR 0109), so no test here can judge them.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, fields
from datetime import UTC, datetime

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from uirasu.adapters.memory_coupon_repository import InMemoryCouponRepository
from uirasu.adapters.memory_feature_flags import InMemoryFeatureFlags
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.app.engine import Engine
from uirasu.config.loader import (
    DestinationConfig,
    RoutingRuleConfig,
    WatchRuleConfig,
    load_config,
)
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.classification import Perk, PerkKind
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind, Destination
from uirasu.domain.url import canonicalize
from uirasu.formatting.formatter import Formatter, watch_template_values
from uirasu.media import CardFormat, CardStyle, OfferImages, card_text
from uirasu.ports.feature_flags import FLAG_OFFER_CARDS
from uirasu.ports.http_client import HttpRequest, HttpResponse
from uirasu.ports.publisher import AlertMessage
from uirasu.ports.source import NewComments, PostText, SourceEvent, SourcePost

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
MARK = "zzwording"  # one word with it can only come from the source
TITLE = "SSD Kingston NV2 1TB"
PRODUCT = "https://www.amazon.com.br/dp/B0EXAMPLE1"
PERK_TITLE = "Teste gratuito para SSD"
COUPON_FACTS = "Cupom Mercado Livre\nR$ 30 OFF acima de R$ 299\nCupom: EXAMPLE30"

WORDING = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", max_size=20).map(lambda s: MARK + s)


@dataclass(frozen=True, slots=True, kw_only=True)
class _RawWithPost(RawOffer):
    """What a careless Source plugin may hand over: the raw post next to the facts."""

    post_text: str
    photo_url: str


@dataclass(frozen=True, slots=True, kw_only=True)
class _OfferWithPost(Offer):
    post_text: str
    photo_url: str


def _photo(wording: str) -> str:
    return f"https://img.example.invalid/{wording}.jpg"


def _raw(title: str, price: str, url: str, wording: str | None) -> RawOffer:
    if wording is None:
        return RawOffer(title, price, "example", NOW, url=url, coupon="NV2OFF")
    return _RawWithPost(
        title,
        price,
        "example",
        NOW,
        url=url,
        coupon="NV2OFF",
        payment_terms=f"{wording} no pix",
        suggested_niche=wording,
        post_text=f"{wording}! {title}",
        photo_url=_photo(wording),
    )


def _offer(wording: str | None = None) -> Offer:
    offer = OfferNormalizer(MARKET_BR).normalize(_raw(TITLE, "299,90", PRODUCT, wording))
    if wording is None:
        return offer
    return _OfferWithPost(
        **{field.name: getattr(offer, field.name) for field in fields(Offer)},
        post_text=f"{wording}! {TITLE}",
        photo_url=_photo(wording),
    )


class _Recorder:
    def __init__(self) -> None:
        self.published: list[tuple[str, AlertMessage]] = []
        self.edited: list[tuple[str, AlertMessage]] = []

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        self.published.append((destination.id, message))
        return f"message-{len(self.published)}"

    async def edit(self, publication_id: str, message: AlertMessage) -> None:
        self.edited.append((publication_id, message))


_BASE = load_config(DEFAULT_CONFIG)
_CONFIG = _BASE.model_copy(
    update={
        "destinations": (
            *_BASE.destinations,
            DestinationConfig(id="watch-dm", kind="personal", publisher="terminal", target="dm"),
        ),
        "routing_rules": (
            *_BASE.routing_rules,
            RoutingRuleConfig(
                market="BR", niche="*", classification="coupon", destinations=("public-general",)
            ),
        ),
        "watches": (
            WatchRuleConfig(
                id="ssd",
                name="SSD",
                market="BR",
                required_words=("ssd",),
                destinations=("watch-dm",),
            ),
        ),
    }
)


def _story(wording: str | None) -> _Recorder:
    """Every publishing path of the engine, with or without source material around the facts."""
    recorder = _Recorder()
    engine = Engine(
        _CONFIG,
        {"terminal": recorder},
        InMemoryOfferRepository(),
        coupons=InMemoryCouponRepository(),
        clock=lambda: NOW,
    )

    def said(facts: str) -> str:
        return facts if wording is None else f"{wording}\n{facts}\n{wording} {_photo(wording)}"

    def comments(post_id: str, *texts: str) -> NewComments:
        found = tuple(SourceComment(NOW, said(text)) for text in texts)
        return NewComments("example", post_id, NOW, found)

    events: tuple[SourceEvent, ...] = (
        SourcePost("example", "offer", NOW, _raw(TITLE, "299,90", PRODUCT, wording)),
        comments("offer", "comprei", "peguei"),  # a Great Deal: also goes to the general channel
        SourcePost(
            "example", "perk", NOW, _raw(PERK_TITLE, "", "https://example.org/trial", wording)
        ),
        PostText("example", "coupon", NOW, said(COUPON_FACTS)),
        comments("coupon", "esgotado"),  # ends the coupon: every message of it is edited
        PostText("example", "chatter", NOW, said("Bom dia")),
    )

    async def play() -> None:
        for event in events:
            await engine.handle(event)
        await engine.add_details("example", "offer", ("Resumo.",), ended=True)

    asyncio.run(play())
    return recorder


@pytest.fixture(scope="module")
def plain() -> _Recorder:
    return _story(None)


def test_the_story_takes_every_publishing_path(plain: _Recorder) -> None:
    """Without this, an engine that published nothing would pass every comparison below."""
    assert {(where, message.kind) for where, message in plain.published} == {
        ("personal-resale", AlertKind.RESALE_OPPORTUNITY),
        ("public-hardware", AlertKind.PROMOTION),
        ("public-general", AlertKind.PROMOTION),
        ("watch-dm", AlertKind.WATCH_MATCH),
        ("public-hardware", AlertKind.PERK),
        ("public-general", AlertKind.PERK),
        ("public-general", AlertKind.COUPON),
    }
    assert {message.kind for _, message in plain.edited} == {
        AlertKind.RESALE_OPPORTUNITY,
        AlertKind.PROMOTION,
        AlertKind.WATCH_MATCH,
        AlertKind.COUPON,
    }


@settings(max_examples=20, deadline=None)
@given(wording=WORDING)
def test_source_material_never_changes_what_the_engine_sends(wording: str) -> None:
    clean, carrying = _story(None), _story(wording)
    assert carrying.published == clean.published
    assert carrying.edited == clean.edited
    assert MARK not in repr((carrying.published, carrying.edited))


@pytest.mark.parametrize("ended", [False, True])
@given(wording=WORDING)
def test_the_formatter_ignores_a_post_carried_by_the_offer(ended: bool, wording: str) -> None:
    formatter = Formatter()

    def alert(offer: Offer) -> AlertMessage:
        return formatter.alert(offer, kind=AlertKind.PROMOTION, link=PRODUCT, ended=ended)

    message = alert(_offer(wording))
    assert message == alert(_offer())
    assert message.title == TITLE
    assert message.price == "R$ 299,90"
    assert message.coupon == "Cupom: NV2OFF"
    assert message.link == PRODUCT
    assert message.preview_url is None


@given(wording=WORDING)
def test_a_watch_template_cannot_reach_the_post(wording: str) -> None:
    assert watch_template_values(_offer(wording), None) == watch_template_values(_offer(), None)


def test_a_perk_shows_only_its_title_benefit_and_link() -> None:
    link = canonicalize("https://example.org/trial")
    message = Formatter().perk(
        Perk(PERK_TITLE, link, PerkKind.SUBSCRIPTION, None), link=link.value, niche="hardware"
    )
    assert message == AlertMessage(
        kind=AlertKind.PERK,
        title=PERK_TITLE,
        price="Benefício de assinatura",
        link=link.value,
        niche=message.niche,
    )


@given(wording=WORDING)
def test_offer_card_inputs_are_the_same_with_source_material(wording: str) -> None:
    def text_of(offer: Offer) -> object:
        message = Formatter().alert(offer, kind=AlertKind.PROMOTION, link=PRODUCT, niche="hardware")
        return card_text(message, affiliate=False, on=NOW.date())

    assert text_of(_offer()) is not None
    assert text_of(_offer(wording)) == text_of(_offer())


def test_a_source_photo_is_never_requested_for_a_card() -> None:
    """Only a store's official ``ImageProgram`` opens an image address (ADR 0049)."""
    requests: list[HttpRequest] = []

    class Http:
        async def fetch(self, request: HttpRequest) -> HttpResponse:
            requests.append(request)
            raise AssertionError("a source photo was requested")

    images = OfferImages(
        Http(),
        InMemoryFeatureFlags(flags={FLAG_OFFER_CARDS: True}),
        CardStyle(brand="Uirasu"),
        clock=lambda: NOW,
    )
    message = Formatter().alert(_offer(MARK), kind=AlertKind.PROMOTION, link=PRODUCT)
    image = asyncio.run(
        images.for_alert(
            message,
            image_url=_photo(MARK),
            program=None,
            card_format=CardFormat.X,
            affiliate=False,
        )
    )
    assert requests == []
    assert image is not None
    assert image.is_card
