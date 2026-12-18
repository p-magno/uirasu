"""The shopper action of an alert: open the product page or an official cart (#212, ADR 0088).

The alert only carries a URL for the shopper to open. Uirasu never places an order, submits
credentials, or marks a purchase: the shopper reviews, checks out and pays in the store.

A cart link is used only for a retailer listed in ``CART_BUILDERS``, and a retailer is listed
only with an official, current source recorded in the README and a test. None qualifies today
(research of 2026-12-17 in the README), so every action opens the product. An offer seen more
than ``STALE_AFTER`` before the alert is built opens the product and warns that the price may
have changed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from urllib.parse import urlsplit

from uirasu.domain.offer import Offer

__all__ = [
    "CART_BUILDERS",
    "STALE_AFTER",
    "CartBuilder",
    "ShopperAction",
    "ShopperActionKind",
    "ShopperActionReason",
    "shopper_action",
]

_log = logging.getLogger(__name__)

# Flash deals last hours: past this, the cart is never offered and the alert warns (ADR 0088).
STALE_AFTER = timedelta(hours=6)

# (offer, publishable link) -> cart URL keeping the link's attribution, or None if unavailable.
CartBuilder = Callable[[Offer, str], "str | None"]

# Retailer id -> builder. Empty: no retailer documents a usable official cart link today.
CART_BUILDERS: Mapping[str, CartBuilder] = MappingProxyType({})


class ShopperActionKind(StrEnum):
    PRODUCT = "product"
    CART = "cart"


class ShopperActionReason(StrEnum):
    OFFICIAL_CART = "official_cart"
    NO_OFFICIAL_CART = "no_official_cart"
    NOT_A_PRODUCT_PAGE = "not_a_product_page"
    CART_UNAVAILABLE = "cart_unavailable"
    STALE = "stale"
    SOURCE_CART = "source_cart"
    STALE_SOURCE_CART = "stale_source_cart"


# A link that already is a cart (VTEX platform path) has no product page to fall back to.
_CART_REASONS = frozenset(
    {
        ShopperActionReason.OFFICIAL_CART,
        ShopperActionReason.SOURCE_CART,
        ShopperActionReason.STALE_SOURCE_CART,
    }
)
_STALE_REASONS = frozenset({ShopperActionReason.STALE, ShopperActionReason.STALE_SOURCE_CART})
_SOURCE_CART_PATHS = frozenset({"/checkout/cart/add"})


@dataclass(frozen=True)
class ShopperAction:
    """Where the alert's button takes the shopper, and why."""

    url: str
    kind: ShopperActionKind
    reason: ShopperActionReason

    def __post_init__(self) -> None:
        # Canonical product links may be http (the alert already accepted them); a cart is https.
        if not isinstance(self.url, str) or not self.url.startswith(("https://", "http://")):
            raise ValueError("a shopper action opens an http(s) URL.")
        if not isinstance(self.kind, ShopperActionKind):
            raise ValueError(f"kind must be a ShopperActionKind, got {self.kind!r}.")
        if not isinstance(self.reason, ShopperActionReason):
            raise ValueError(f"reason must be a ShopperActionReason, got {self.reason!r}.")
        is_cart = self.kind is ShopperActionKind.CART
        if is_cart != (self.reason in _CART_REASONS):
            raise ValueError("only an official cart opens the cart.")
        if is_cart and not self.url.startswith("https://"):
            raise ValueError("a cart opens an https URL.")

    @property
    def is_stale(self) -> bool:
        return self.reason in _STALE_REASONS


def _is_source_cart(link: str) -> bool:
    parts = urlsplit(link)
    return parts.scheme == "https" and parts.path.rstrip("/") in _SOURCE_CART_PATHS


def _product(link: str, reason: ShopperActionReason) -> ShopperAction:
    return ShopperAction(link, ShopperActionKind.PRODUCT, reason)


def shopper_action(
    offer: Offer,
    link: str | None,
    *,
    now: datetime,
    builders: Mapping[str, CartBuilder] = CART_BUILDERS,
) -> ShopperAction | None:
    """The action for ``offer`` whose publishable ``link`` is already chosen; None without one."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware.")
    if link is None:
        return None
    stale = now - offer.observed_at > STALE_AFTER
    if _is_source_cart(link):
        # The source sent a cart link: label it honestly; past six hours it still opens the
        # cart, with the warning, because no product page exists to open instead (ADR 0088).
        reason = ShopperActionReason.STALE_SOURCE_CART if stale else ShopperActionReason.SOURCE_CART
        return ShopperAction(link, ShopperActionKind.CART, reason)
    if stale:
        return _product(link, ShopperActionReason.STALE)
    url = offer.url
    if url is None or url.native_id is None:
        return _product(link, ShopperActionReason.NOT_A_PRODUCT_PAGE)
    builder = builders.get(url.retailer or "")
    if builder is None:
        return _product(link, ShopperActionReason.NO_OFFICIAL_CART)
    try:
        cart = builder(offer, link)
        if cart:
            return ShopperAction(cart, ShopperActionKind.CART, ShopperActionReason.OFFICIAL_CART)
    except ValueError as error:
        _log.warning("cart link unavailable", extra={"error_type": type(error).__name__})
    return _product(link, ShopperActionReason.CART_UNAVAILABLE)
