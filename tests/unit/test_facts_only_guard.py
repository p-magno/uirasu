"""Facts only: a source's wording and photos never reach a message (ADR 0044, ADR 0109, #137).

Two layers are checked apart, because the normalizer drops whatever a ``RawOffer`` has beyond its
own fields:

- **engine**: a whole story of posts, comments and texts, with and without source material, must
  send and edit the same messages. A Formatter that leaked an extra field would not be noticed here;
- **Formatter**: each method that writes a message or an alert line gets an Offer, Coupon or Perk
  that still carries the post, and must answer as it does for the plain one.

Source material may still steer an alert without being shown: a pricing-error phrase in
``payment_terms`` makes a Possible Price Bug, and a known ``suggested_niche`` fills a missing Niche
(``tests/integration/test_suggested_niche.py``). All data here is invented.

``title``, ``coupon`` and ``store`` of a ``RawOffer`` are the facts themselves: choosing what goes
in them belongs to the Source (ADR 0109), so no test here can judge them.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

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
from uirasu.domain.anomaly import PriceAnomaly
from uirasu.domain.classification import Perk, PerkKind
from uirasu.domain.coupon import Coupon, parse_coupons
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.resale import find_resale_opportunities
from uirasu.domain.routing import AlertKind, Destination
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.domain.subscriber_watch import (
    SubscriberWatch,
    SubscriberWatchMatch,
    WatchDraft,
    WatchStatus,
)
from uirasu.domain.url import canonicalize
from uirasu.domain.watch import WatchCriteria, WatchMatch
from uirasu.domain.watch_template import WatchTemplate
from uirasu.formatting.formatter import Formatter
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
NO_NICHE_TITLE = "Gizmo Zeta Azul"  # no Niche rule of the example taxonomy matches it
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


@dataclass(frozen=True, slots=True, kw_only=True)
class _CouponWithPost(Coupon):
    post_text: str
    photo_url: str


@dataclass(frozen=True, slots=True, kw_only=True)
class _PerkWithPost(Perk):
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
            "example",
            "no-niche",
            NOW,
            _raw(NO_NICHE_TITLE, "99,90", "https://www.amazon.com.br/dp/B0EXAMPLE9", wording),
        ),
        comments("no-niche", "comprei", "peguei"),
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
    assert ("public-general", NO_NICHE_TITLE) in {(w, m.title) for w, m in plain.published}


def test_the_story_reaches_the_unknown_suggested_niche(caplog: pytest.LogCaptureFixture) -> None:
    _story(MARK)
    assert "suggested niche is not in the taxonomy, ignored" in caplog.messages


@settings(max_examples=20, deadline=None)
@given(wording=WORDING)
def test_source_material_never_changes_what_the_engine_sends(wording: str) -> None:
    """The engine only: the normalizer drops the extra fields before the Formatter sees them."""
    clean, carrying = _story(None), _story(wording)
    assert carrying.published == clean.published
    assert carrying.edited == clean.edited
    assert MARK not in repr((carrying.published, carrying.edited))


def test_a_pricing_error_phrase_in_the_payment_terms_steers_the_alert_but_is_never_shown() -> None:
    def kinds(payment_terms: str | None) -> tuple[set[AlertKind], str]:
        recorder = _Recorder()
        engine = Engine(_BASE, {"terminal": recorder}, InMemoryOfferRepository(), clock=lambda: NOW)
        raw = replace(_raw(TITLE, "299,90", PRODUCT, None), payment_terms=payment_terms)
        asyncio.run(engine.handle(SourcePost("example", "1", NOW, raw)))
        return {message.kind for _, message in recorder.published}, repr(recorder.published)

    assert AlertKind.PROMOTION in kinds(None)[0]
    steered, shown = kinds(f"promobug {MARK}")
    assert AlertKind.POSSIBLE_PRICE_BUG in steered
    assert AlertKind.PROMOTION not in steered
    assert "promobug" not in shown.casefold()
    assert MARK not in shown


_SELLER = SellerReliability(ReliabilityLevel.UNREPORTED, "no data")
_WATCH = _CONFIG.watches[0].to_rule()


def _promotion(offer: Offer) -> dict[str, Any]:
    return {"kind": AlertKind.PROMOTION}


def _price_bug(offer: Offer) -> dict[str, Any]:
    return {"kind": AlertKind.POSSIBLE_PRICE_BUG}


def _resale(offer: Offer) -> dict[str, Any]:
    items = [item.to_item() for item in _CONFIG.curated_items]
    (found,) = find_resale_opportunities(offer, items, _SELLER)
    return {"kind": AlertKind.RESALE_OPPORTUNITY, "resale": found}


def _anomaly(offer: Offer) -> dict[str, Any]:
    found = PriceAnomaly(offer, Money(Decimal(600), "BRL"), Decimal(50), 7, _SELLER)
    return {"kind": AlertKind.RESALE_OPPORTUNITY, "anomaly": found}


def _watch(offer: Offer) -> dict[str, Any]:
    return {"kind": AlertKind.WATCH_MATCH, "watch": WatchMatch(_WATCH, offer)}


@pytest.mark.parametrize("ended", [False, True], ids=["live", "ended"])
@pytest.mark.parametrize("inputs", [_promotion, _price_bug, _resale, _anomaly, _watch])
@given(wording=WORDING)
def test_no_alert_shows_a_post_carried_by_the_offer(
    inputs: Callable[[Offer], dict[str, Any]], ended: bool, wording: str
) -> None:
    def alert(offer: Offer) -> AlertMessage:
        return Formatter().alert(offer, link=PRODUCT, ended=ended, **inputs(offer))

    message = alert(_offer(wording))
    assert message == alert(_offer())
    assert MARK not in repr(message)
    assert message.title == TITLE
    assert message.price == "R$ 299,90"
    assert message.coupon == "Cupom: NV2OFF"
    assert message.link == PRODUCT
    assert message.preview_url is None


@pytest.mark.parametrize(
    "template", [None, WatchTemplate("{product} {price} {store}")], ids=["default", "template"]
)
@given(wording=WORDING)
def test_no_subscriber_watch_line_shows_a_post_carried_by_the_offer(
    template: WatchTemplate | None, wording: str
) -> None:
    draft = WatchDraft("SSD", WatchCriteria(market=MARKET_BR, required_words=("ssd",)))
    watch = SubscriberWatch("w1", "owner-a", draft, WatchStatus.ACTIVE, 1, NOW, NOW, template)

    def line(offer: Offer) -> str:
        return Formatter().subscriber_watch_line(SubscriberWatchMatch(watch, offer))

    assert line(_offer(wording)) == line(_offer())
    assert MARK not in line(_offer(wording))


@pytest.mark.parametrize("ended", [False, True], ids=["live", "ended"])
@given(wording=WORDING)
def test_no_coupon_message_shows_a_post_carried_by_the_coupon(ended: bool, wording: str) -> None:
    (coupon,) = parse_coupons(COUPON_FACTS, posted_at=NOW)
    carrying = _CouponWithPost(
        **{field.name: getattr(coupon, field.name) for field in fields(Coupon)},
        post_text=f"{wording}! {COUPON_FACTS}",
        photo_url=_photo(wording),
    )
    page = "https://www.mercadolivre.com.br/cupons"
    message = Formatter().coupon(carrying, link=page, ended=ended)
    assert message == Formatter().coupon(coupon, link=page, ended=ended)
    assert MARK not in repr(message)


@given(wording=WORDING)
def test_no_perk_message_shows_a_post_carried_by_the_perk(wording: str) -> None:
    link = canonicalize("https://example.org/trial")
    perk = Perk(PERK_TITLE, link, PerkKind.SUBSCRIPTION, NOW)
    carrying = _PerkWithPost(
        **{field.name: getattr(perk, field.name) for field in fields(Perk)},
        post_text=f"{wording}! {PERK_TITLE}",
        photo_url=_photo(wording),
    )
    message = Formatter().perk(carrying, link=link.value, niche="hardware")
    assert message == Formatter().perk(perk, link=link.value, niche="hardware")
    assert MARK not in repr(message)
    assert message.title == PERK_TITLE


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
