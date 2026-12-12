"""Curated resale radar: Curated Items, exact Net Margin, and Resale Opportunities (ADR 0004).

A **Curated Item** is a Product selected for resale, with its expected resale price, shipping,
marketplace fees, and minimum target **Net Margin**. It matches an Offer through any of its
Product Keys (one per store, plus aliases; ADR 0007) in the same Market.

**Net Margin** = expected resale price - purchase price - shipping - marketplace fees, where the
fees are ``expected resale price x fee percent / 100 + fixed fee``. It is expressed in Money and as
a percentage of the purchase price, the return on the money invested (ADR 0028). All arithmetic is
exact ``Decimal``; threshold comparisons use exact fractions, so they never depend on the
``Decimal`` context precision.

An Offer is a **Resale Opportunity** for an item when it reaches every minimum the item configures
(the amount, the percentage, or both). When the seller is ``caution`` (ADR 0005) the opportunity is
still reported, but its automatic alert is suppressed.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from fractions import Fraction

from uirasu.domain.money import CurrencyMismatchError, Market, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyError, ProductKeyKind, title_signature
from uirasu.domain.seller import SellerReliability

__all__ = [
    "CuratedItem",
    "NetMargin",
    "ResaleOpportunity",
    "find_resale_opportunities",
    "net_margin",
]

_HUNDRED = Decimal(100)
# Every amount here has a handful of digits, so this precision makes sums, products, and the fee
# percentage exact whatever the caller's Decimal context is.
_EXACT = Context(prec=100)


@contextmanager
def _exact() -> Iterator[None]:
    with localcontext(_EXACT):
        yield


def _money_in(value: object, currency: str, what: str, *, positive: bool = False) -> Money:
    if not isinstance(value, Money):
        raise ValueError(f"{what} must be Money, got {type(value).__name__}.")
    if value.currency != currency:
        raise CurrencyMismatchError(
            f"{what} is in {value.currency}, the item's market uses {currency}."
        )
    if positive and not value.is_positive:
        raise ValueError(f"{what} must be greater than zero, got {value}.")
    if value.is_negative:
        raise ValueError(f"{what} must not be negative, got {value}.")
    return value


def _percent(value: object, what: str, *, upper: Decimal | None = None) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError(f"{what} must be a non-negative Decimal, got {value!r}.")
    if upper is not None and value > upper:
        raise ValueError(f"{what} must be at most {upper}, got {value}.")
    return value


@dataclass(frozen=True, slots=True)
class CuratedItem:
    """A Product tracked for resale, with its costs and minimum Net Margin."""

    id: str
    name: str
    market: Market
    product_keys: frozenset[ProductKey]
    expected_resale_price: Money
    shipping_cost: Money
    marketplace_fee_percent: Decimal
    marketplace_fee_fixed: Money
    min_net_margin: Money | None = None
    min_net_margin_percent: Decimal | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("id must be a non-empty string.")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string.")
        if not isinstance(self.market, Market):
            raise ValueError(f"market must be a Market, got {type(self.market).__name__}.")
        if isinstance(self.product_keys, ProductKey | str):
            raise ValueError("product_keys must be a collection of ProductKey values.")
        keys = frozenset(self.product_keys)
        if not keys or not all(isinstance(k, ProductKey) for k in keys):
            raise ValueError("product_keys must hold at least one ProductKey.")
        object.__setattr__(self, "product_keys", keys)
        currency = self.market.currency
        _money_in(self.expected_resale_price, currency, "expected_resale_price", positive=True)
        _money_in(self.shipping_cost, currency, "shipping_cost")
        _money_in(self.marketplace_fee_fixed, currency, "marketplace_fee_fixed")
        _percent(self.marketplace_fee_percent, "marketplace_fee_percent", upper=_HUNDRED)
        if self.min_net_margin is None and self.min_net_margin_percent is None:
            raise ValueError(f"curated item {self.id!r} needs a minimum amount and/or percentage.")
        if self.min_net_margin is not None:
            _money_in(self.min_net_margin, currency, "min_net_margin")
        if self.min_net_margin_percent is not None:
            _percent(self.min_net_margin_percent, "min_net_margin_percent")

    @property
    def marketplace_fees(self) -> Money:
        """Fees charged on the expected resale price: percentage plus fixed fee."""
        with _exact():
            percent_part = (
                self.expected_resale_price.amount * self.marketplace_fee_percent / _HUNDRED
            )
            return Money(percent_part + self.marketplace_fee_fixed.amount, self.market.currency)

    def matches(self, offer: Offer) -> bool:
        """Whether ``offer`` is this item, in the same Market (ADR 0007).

        It matches through the Offer's own Product Key (usually the store's native ID), or, when
        the item lists title keys (aliases for linkless posts and stores without native IDs),
        through the signature of the Offer title, so a title alias also matches an Offer that
        carries a store link.
        """
        if offer.market != self.market:
            return False
        if offer.product_key in self.product_keys:
            return True
        if not any(k.kind is ProductKeyKind.TITLE for k in self.product_keys):
            return False
        try:
            alias = ProductKey(ProductKeyKind.TITLE, title_signature(offer.title))
        except ProductKeyError:
            return False
        return alias in self.product_keys


@dataclass(frozen=True, slots=True)
class NetMargin:
    """Net Margin of buying at ``purchase_price``: amount and percentage of the purchase price."""

    amount: Money
    purchase_price: Money
    fees: Money

    def __post_init__(self) -> None:
        for name in ("amount", "purchase_price", "fees"):
            if not isinstance(getattr(self, name), Money):
                raise ValueError(f"{name} must be Money.")
        currency = self.purchase_price.currency
        if self.amount.currency != currency or self.fees.currency != currency:
            raise CurrencyMismatchError("amount, purchase_price, and fees must share a currency.")
        if not self.purchase_price.is_positive:
            raise ValueError(
                f"purchase_price must be greater than zero, got {self.purchase_price}."
            )

    @property
    def percent(self) -> Decimal:
        """Net Margin as a percentage of the purchase price (ADR 0028)."""
        with _exact():
            return self.amount.amount * _HUNDRED / self.purchase_price.amount

    def reaches(self, item: CuratedItem) -> bool:
        """Whether every minimum the item configures is reached (exact comparison)."""
        if item.market.currency != self.purchase_price.currency:
            raise CurrencyMismatchError(
                f"margin is in {self.purchase_price.currency}, item {item.id!r} in "
                f"{item.market.currency}."
            )
        if item.min_net_margin is not None and self.amount < item.min_net_margin:
            return False
        if item.min_net_margin_percent is not None:
            gained = Fraction(self.amount.amount) * 100
            needed = Fraction(item.min_net_margin_percent) * Fraction(self.purchase_price.amount)
            if gained < needed:
                return False
        return True


def net_margin(item: CuratedItem, purchase_price: Money) -> NetMargin:
    """Exact Net Margin of buying ``item`` at ``purchase_price``.

    Raises:
        CurrencyMismatchError: if the price is not in the item's market currency.
        ValueError: if the price is not positive.
    """
    if not isinstance(item, CuratedItem):
        raise TypeError(f"expected CuratedItem, got {type(item).__name__}.")
    if not isinstance(purchase_price, Money):
        raise TypeError(f"purchase_price must be Money, got {type(purchase_price).__name__}.")
    if purchase_price.currency != item.market.currency:
        raise CurrencyMismatchError(
            f"offer price is in {purchase_price.currency}, curated item {item.id!r} in "
            f"{item.market.currency}."
        )
    if not purchase_price.is_positive:
        raise ValueError(f"purchase_price must be greater than zero, got {purchase_price}.")
    fees = item.marketplace_fees
    with _exact():
        amount = item.expected_resale_price - purchase_price - item.shipping_cost - fees
    return NetMargin(amount=amount, purchase_price=purchase_price, fees=fees)


@dataclass(frozen=True, slots=True)
class ResaleOpportunity:
    """An Offer that reaches a Curated Item's minimum Net Margin."""

    item: CuratedItem
    offer: Offer
    margin: NetMargin
    seller: SellerReliability

    @property
    def automatic_alert(self) -> bool:
        """``False`` when the seller is ``caution``: report it, but do not alert automatically."""
        return self.seller.allows_automatic_resale_alert


def find_resale_opportunities(
    offer: Offer, items: Iterable[CuratedItem], seller: SellerReliability
) -> tuple[ResaleOpportunity, ...]:
    """Every Curated Item that ``offer`` matches and whose minimum Net Margin it reaches."""
    if not isinstance(offer, Offer):
        raise TypeError(f"expected Offer, got {type(offer).__name__}.")
    if not isinstance(seller, SellerReliability):
        raise TypeError(f"expected SellerReliability, got {type(seller).__name__}.")
    found = []
    for item in items:
        if not isinstance(item, CuratedItem):
            raise TypeError(f"items must contain CuratedItem values, got {type(item).__name__}.")
        if not item.matches(offer):
            continue
        margin = net_margin(item, offer.price)
        if margin.reaches(item):
            found.append(ResaleOpportunity(item=item, offer=offer, margin=margin, seller=seller))
    return tuple(found)
