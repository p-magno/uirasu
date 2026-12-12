"""The Formatter: what an alert says, as named parts (ADR 0008, ADR 0031, ADR 0032).

``Formatter.alert`` turns an Offer and what the engine decided about it into an ``AlertMessage``
for the Publisher. Every phrase comes from the catalog of the Offer's Market locale, so the domain
holds no user-facing text:

- **Phase 1** essentials: title, price in the market format, link, coupon, niche tag, and the
  Seller Reliability note (``unreported`` gets a neutral reminder to check the seller);
- warnings: a Possible Price Bug gets the cancellation warning and the physical-receipt reminder;
  a Resale Opportunity gets the physical-receipt reminder, plus a check-the-seller warning when its
  seller is ``caution`` (no automatic alert, ADR 0005);
- details: the resale item and its Net Margin (amount and percentage of the purchase price, ADR
  0028), then any Phase 2 enrichment.

A **Phase 2** edit calls ``alert`` again with the enrichment (``details``) or ``ended=True`` and
sends the whole new message (ADR 0036). The same inputs always give the same message.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal

from uirasu.domain.money import format_price
from uirasu.domain.niche import UNCATEGORIZED
from uirasu.domain.offer import Offer
from uirasu.domain.resale import ResaleOpportunity
from uirasu.domain.routing import AlertKind
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.formatting.catalog import CATALOGS, MissingTextError, phrase
from uirasu.ports.publisher import AlertMessage

__all__ = ["Formatter"]

_SELLER_KEYS = {
    ReliabilityLevel.VERIFIED: "seller_verified",
    ReliabilityLevel.CAUTION: "seller_caution",
    ReliabilityLevel.UNREPORTED: "seller_unreported",
}
_ONE_DECIMAL = Decimal("0.1")


class Formatter:
    """Renders alerts from the text catalogs (``CATALOGS`` unless others are given)."""

    def __init__(self, catalogs: Mapping[str, Mapping[str, str]] = CATALOGS) -> None:
        self._catalogs = catalogs

    def _catalog(self, locale: str) -> Mapping[str, str]:
        catalog = self._catalogs.get(locale)
        if catalog is None:
            raise MissingTextError(f"no alert text catalog for locale {locale!r}.")
        return catalog

    def alert(
        self,
        offer: Offer,
        *,
        kind: AlertKind,
        link: str,
        seller: SellerReliability | None = None,
        niche: str | None = None,
        resale: ResaleOpportunity | None = None,
        details: Sequence[str] = (),
        ended: bool = False,
    ) -> AlertMessage:
        """The whole message for ``offer`` (Phase 1, or Phase 2 with ``details``/``ended``)."""
        if not isinstance(offer, Offer):
            raise TypeError(f"expected Offer, got {type(offer).__name__}.")
        if not isinstance(kind, AlertKind):
            raise TypeError(f"kind must be an AlertKind, got {type(kind).__name__}.")
        if (kind is AlertKind.RESALE_OPPORTUNITY) != (resale is not None):
            raise ValueError("a Resale Opportunity alert needs its ResaleOpportunity, and only it.")
        if resale is not None and resale.offer != offer:
            raise ValueError("resale must be the opportunity of this Offer.")
        if seller is not None and not isinstance(seller, SellerReliability):
            raise TypeError(f"seller must be SellerReliability, got {type(seller).__name__}.")
        if isinstance(details, str):
            raise TypeError("details must be a collection of texts, not one string.")
        catalog = self._catalog(offer.market.locale)
        level = ReliabilityLevel.UNREPORTED if seller is None else seller.level
        warnings: list[str] = []
        lines: list[str] = []
        if kind is AlertKind.POSSIBLE_PRICE_BUG:
            warnings += [phrase(catalog, "price_bug_warning"), phrase(catalog, "physical_receipt")]
        if resale is not None:
            warnings.append(phrase(catalog, "physical_receipt"))
            if not resale.automatic_alert:
                warnings.append(phrase(catalog, "resale_manual"))
            lines += self._resale_lines(catalog, resale)
        if ended:
            lines.insert(0, phrase(catalog, "ended"))
        lines += list(details)
        return AlertMessage(
            kind=kind,
            title=offer.title,
            price=format_price(offer.price, offer.market),
            link=link,
            coupon=phrase(catalog, "coupon", coupon=offer.coupon) if offer.coupon else None,
            niche=f"#{niche}" if niche and niche != UNCATEGORIZED else None,
            seller=phrase(catalog, _SELLER_KEYS[level]),
            warnings=tuple(warnings),
            details=tuple(lines),
        )

    @staticmethod
    def _resale_lines(catalog: Mapping[str, str], resale: ResaleOpportunity) -> list[str]:
        market = resale.offer.market
        percent = resale.margin.percent.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)
        shown = f"{percent:f}".replace(".", phrase(catalog, "decimal_separator"))
        return [
            phrase(catalog, "resale_item", item=resale.item.name),
            phrase(
                catalog,
                "resale_margin",
                amount=format_price(resale.margin.amount, market),
                percent=shown,
            ),
        ]
