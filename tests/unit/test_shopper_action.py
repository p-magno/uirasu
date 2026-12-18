"""The shopper action of an alert: open the product or an official cart (issue #212, ADR 0088).

Synthetic offers and synthetic cart builders only: no real store documents a cart link today.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import MappingProxyType

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.routing import AlertKind
from uirasu.domain.shopper_action import (
    CART_BUILDERS,
    STALE_AFTER,
    ShopperAction,
    ShopperActionKind,
    ShopperActionReason,
    shopper_action,
)
from uirasu.domain.url import CanonicalUrl
from uirasu.ports.publisher import AlertMessage

pytestmark = pytest.mark.unit

SEEN = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
LINK = "https://www.example-store.com.br/p/123?aff=channel"


def offer(*, store: str | None = "example", native_id: str | None = "123") -> Offer:
    return Offer(
        "Tênis exemplo",
        Money(Decimal("199.90"), "BRL"),
        MARKET_BR,
        ProductKey(ProductKeyKind.NATIVE, "example:123"),
        "synthetic",
        SEEN,
        url=CanonicalUrl("https://www.example-store.com.br/p/123", "example", native_id),
        store=store,
    )


def cart(offer: Offer, link: str) -> str:
    """A synthetic builder that keeps the attribution query of the publishable link."""
    query = link.partition("?")[2]
    return f"https://www.example-store.com.br/cart/add?id={offer.url.native_id}&{query}"


BUILDERS = MappingProxyType({"example": cart})


def test_no_store_has_an_official_cart_today() -> None:
    assert dict(CART_BUILDERS) == {}
    action = shopper_action(offer(), LINK, now=SEEN)
    assert action == ShopperAction(
        LINK, ShopperActionKind.PRODUCT, ShopperActionReason.NO_OFFICIAL_CART
    )


def test_a_documented_cart_keeps_the_attribution() -> None:
    action = shopper_action(offer(), LINK, now=SEEN, builders=BUILDERS)
    assert action.kind is ShopperActionKind.CART
    assert action.reason is ShopperActionReason.OFFICIAL_CART
    assert action.url.endswith("aff=channel")


def test_a_stale_offer_opens_the_product() -> None:
    late = SEEN + STALE_AFTER + timedelta(seconds=1)
    action = shopper_action(offer(), LINK, now=late, builders=BUILDERS)
    assert action == ShopperAction(LINK, ShopperActionKind.PRODUCT, ShopperActionReason.STALE)
    assert action.is_stale
    on_time = shopper_action(offer(), LINK, now=SEEN + STALE_AFTER, builders=BUILDERS)
    assert on_time.kind is ShopperActionKind.CART


def test_stale_wins_even_without_a_cart() -> None:
    late = SEEN + timedelta(hours=7)
    assert shopper_action(offer(), LINK, now=late).reason is ShopperActionReason.STALE


def test_without_a_product_page_there_is_no_cart() -> None:
    action = shopper_action(offer(native_id=None), LINK, now=SEEN, builders=BUILDERS)
    assert action.kind is ShopperActionKind.PRODUCT
    assert action.reason is ShopperActionReason.NOT_A_PRODUCT_PAGE


def test_a_failing_or_empty_builder_falls_back_to_the_product() -> None:
    def broken(offer: Offer, link: str) -> str:
        raise ValueError("cart unavailable")

    for builder in (broken, lambda offer, link: None, lambda offer, link: ""):
        action = shopper_action(offer(), LINK, now=SEEN, builders={"example": builder})
        assert action.kind is ShopperActionKind.PRODUCT
        assert action.reason is ShopperActionReason.CART_UNAVAILABLE
        assert action.url == LINK


def test_a_cart_must_be_https() -> None:
    action = shopper_action(
        offer(), LINK, now=SEEN, builders={"example": lambda o, link: "http://x.example/cart"}
    )
    assert action.reason is ShopperActionReason.CART_UNAVAILABLE


def test_no_link_means_no_action() -> None:
    assert shopper_action(offer(), None, now=SEEN, builders=BUILDERS) is None


def test_the_clock_must_be_aware() -> None:
    with pytest.raises(ValueError, match="now"):
        shopper_action(offer(), LINK, now=datetime(2026, 12, 17), builders=BUILDERS)


def test_the_action_is_validated() -> None:
    with pytest.raises(ValueError, match="http"):
        ShopperAction("javascript:alert(1)", ShopperActionKind.PRODUCT, ShopperActionReason.STALE)
    with pytest.raises(ValueError, match="https"):
        ShopperAction(
            "http://x.example/cart", ShopperActionKind.CART, ShopperActionReason.OFFICIAL_CART
        )


def test_an_http_product_link_is_kept() -> None:
    """A canonical http link (accepted by the alert) must not stop the engine."""
    plain = "http://www.kabum.com.br/produto/900002/x"
    action = shopper_action(offer(), plain, now=SEEN)
    assert action.url == plain
    assert action.kind is ShopperActionKind.PRODUCT
    with pytest.raises(ValueError, match="cart"):
        ShopperAction(LINK, ShopperActionKind.CART, ShopperActionReason.STALE)


def test_the_message_link_follows_the_action() -> None:
    action = shopper_action(offer(), LINK, now=SEEN, builders=BUILDERS)
    message = AlertMessage(AlertKind.PROMOTION, "Tênis", "R$ 199,90", action.url, action=action)
    assert message.link == action.url
    with pytest.raises(ValueError, match="link"):
        AlertMessage(AlertKind.PROMOTION, "Tênis", "R$ 199,90", LINK, action=action)
    with pytest.raises(TypeError, match="ShopperAction"):
        AlertMessage(AlertKind.PROMOTION, "Tênis", "R$ 199,90", LINK, action="cart")  # type: ignore[arg-type]


@given(st.timedeltas(min_value=timedelta(0), max_value=timedelta(days=30)))
def test_never_a_cart_after_six_hours(elapsed: timedelta) -> None:
    action = shopper_action(offer(), LINK, now=SEEN + elapsed, builders=BUILDERS)
    assert (action.kind is ShopperActionKind.CART) == (elapsed <= STALE_AFTER)
    assert action.is_stale == (elapsed > STALE_AFTER)


@given(st.sampled_from(["other", "another"]))
def test_only_listed_retailers_get_a_cart(retailer: str) -> None:
    base = offer()
    moved = replace(base, url=replace(base.url, retailer=retailer))
    action = shopper_action(moved, LINK, now=SEEN, builders=BUILDERS)
    assert action.kind is ShopperActionKind.PRODUCT


def test_the_terminal_labels_the_button_by_its_kind() -> None:
    from uirasu.adapters.terminal_publisher import render

    product = shopper_action(offer(), LINK, now=SEEN)
    message = AlertMessage(AlertKind.PROMOTION, "Tênis", "R$ 199,90", LINK, action=product)
    assert render(message).endswith(f"Abrir na loja: {LINK}")
    cart = shopper_action(offer(), LINK, now=SEEN, builders=BUILDERS)
    message = AlertMessage(AlertKind.PROMOTION, "Tênis", "R$ 199,90", cart.url, action=cart)
    assert render(message).endswith(f"Abrir carrinho: {cart.url}")


COPAG_CART = "https://www.copag.com.br/checkout/cart/add?qty=1&sc=1&seller=1&sku=2602"


def test_a_cart_link_from_the_source_is_labelled_as_a_cart() -> None:
    action = shopper_action(offer(native_id=None), COPAG_CART, now=SEEN)
    assert action == ShopperAction(
        COPAG_CART, ShopperActionKind.CART, ShopperActionReason.SOURCE_CART
    )
    assert not action.is_stale


def test_a_stale_source_cart_keeps_the_cart_and_warns() -> None:
    late = SEEN + STALE_AFTER + timedelta(minutes=1)
    action = shopper_action(offer(native_id=None), COPAG_CART, now=late)
    assert action.kind is ShopperActionKind.CART
    assert action.reason is ShopperActionReason.STALE_SOURCE_CART
    assert action.is_stale


def test_only_the_cart_path_counts_as_a_source_cart() -> None:
    for link in (
        "https://www.copag.com.br/checkout/cart/addition",
        "http://www.copag.com.br/checkout/cart/add?sku=2602",
        "https://www.copag.com.br/p/baralho?next=/checkout/cart/add",
    ):
        assert shopper_action(offer(), link, now=SEEN).kind is ShopperActionKind.PRODUCT
