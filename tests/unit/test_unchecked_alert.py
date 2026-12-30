"""What a subscriber reads when the store link was not opened (ADR 0116)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.routing import AlertKind
from uirasu.domain.subscriber_watch import (
    SubscriberWatch,
    SubscriberWatchMatch,
    WatchDraft,
    WatchStatus,
)
from uirasu.domain.watch_template import WatchTemplate
from uirasu.formatting.formatter import Formatter
from uirasu.formatting.texts_pt_br import PT_BR
from uirasu.ports.publisher import AlertMessage

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
POST = "https://t.me/canal_exemplo/42"
UNCHECKED = "Produto não conferido na loja: confira o modelo e o vendedor antes de pagar."
FORMATTER = Formatter()


def offer(
    title: str = "Fonte Acme Turbo Drive II VE 850W", coupon: str | None = "EXEMPLO10", **more
) -> Offer:
    raw = RawOffer(title, Decimal("399"), "group", T0, coupon=coupon, **more)
    return OfferNormalizer(MARKET_BR).normalize(raw)


def match(of: Offer, template: str | None = None) -> SubscriberWatchMatch:
    fields = {"name": "Fonte 850W", "required_words": ["fonte"], "max_price": "500"}
    draft = WatchDraft.from_fields(fields, MARKET_BR)
    text = None if template is None else WatchTemplate(template)
    return SubscriberWatchMatch(
        SubscriberWatch("w-1", "s-1", draft, WatchStatus.ACTIVE, 1, T0, T0, text), of
    )


def alert(of: Offer, template: str | None = None, **more) -> AlertMessage:
    options = {"post_url": POST, "now": T0, **more}
    return FORMATTER.unchecked_alert(match(of, template), **options)


def everything(message: AlertMessage) -> str:
    return repr(message)


def test_the_whole_message() -> None:
    assert alert(offer(), niche="hardware") == AlertMessage(
        kind=AlertKind.WATCH_MATCH,
        title="Fonte Acme Turbo Drive II VE 850W",
        price="R$ 399,00",
        link=None,
        coupon="Cupom: EXEMPLO10",
        niche="#hardware",
        warnings=(UNCHECKED,),
        details=("Alerta: Fonte 850W (até R$ 500,00)", f"Post no grupo: {POST}"),
    )


def test_nothing_in_it_can_become_a_button_a_preview_or_a_public_fact() -> None:
    message = alert(offer())
    assert (message.link, message.action, message.preview_url, message.facts) == (None,) * 4


@pytest.mark.parametrize("template", [None, "{product} por {price}"])
def test_a_third_party_link_in_the_text_is_never_repeated(template: str | None) -> None:
    dirty = offer("Fonte Acme 850W https://meli.la/1abc", "EXEMPLO10 amzn.to/2abc")
    message = alert(dirty, template)
    assert "meli.la" not in everything(message)
    assert "amzn.to" not in everything(message)
    assert message.title == "Fonte Acme 850W"
    assert message.coupon == "Cupom: EXEMPLO10"
    assert f"Post no grupo: {POST}" in message.details


def test_a_coupon_that_was_only_a_link_is_left_out() -> None:
    assert alert(offer(coupon="https://meli.la/1abc")).coupon is None
    assert alert(offer(coupon=None)).coupon is None


def test_a_title_that_was_only_a_link_is_refused() -> None:
    with pytest.raises(ValueError, match="title"):
        alert(offer("https://meli.la/1abc"))


@pytest.mark.parametrize(
    "post_url", [None, "https://t.me/c/123/4", "https://meli.la/1abc", f"{POST}?u=https://meli.la"]
)
def test_only_the_address_of_a_public_post_is_accepted(post_url: str | None) -> None:
    with pytest.raises(ValueError, match="public post"):
        alert(offer(), post_url=post_url)


def test_an_offer_with_a_checked_link_has_its_own_alert() -> None:
    checked = offer(url="https://www.amazon.com.br/dp/B000000001")
    with pytest.raises(ValueError, match="checked link"):
        alert(checked)


def test_an_old_post_warns_that_the_price_may_have_changed() -> None:
    limit = timedelta(hours=6)
    assert alert(offer(), now=T0 + limit).warnings == (UNCHECKED,)
    late = alert(offer(), now=T0 + limit + timedelta(seconds=1))
    assert late.warnings == ("O preço pode ter mudado; confira na loja.", UNCHECKED)


def test_a_possible_price_bug_warns_first() -> None:
    assert alert(offer(), price_bug=True).warnings == (
        PT_BR["price_bug_warning"],
        UNCHECKED,
    )


def test_a_naive_clock_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        alert(offer(), now=T0.replace(tzinfo=None))


def test_only_a_match_is_rendered() -> None:
    with pytest.raises(TypeError, match="SubscriberWatchMatch"):
        FORMATTER.unchecked_alert(offer(), post_url=POST, now=T0)  # type: ignore[arg-type]


def test_the_match_is_not_changed() -> None:
    dirty = match(offer("Fonte Acme 850W https://meli.la/1abc"))
    before = replace(dirty)
    FORMATTER.unchecked_alert(dirty, post_url=POST, now=T0)
    assert dirty == before
