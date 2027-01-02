"""The Formatter: what an alert says, as named parts (ADR 0008, ADR 0031, ADR 0032).

``Formatter.alert`` turns an Offer and what the engine decided about it into an ``AlertMessage``
for the Publisher. Every phrase comes from the catalog of the Offer's Market locale, so the domain
holds no user-facing text:

- **Phase 1** essentials: title, price in the market format, link, coupon, niche tag, and the
  Seller Reliability note (``unreported`` gets a neutral reminder to check the seller);
- warnings: a Possible Price Bug gets the cancellation warning and the physical-receipt reminder,
  and a resale alert for an Offer that is also a Possible Price Bug (``price_bug=True``) gets the
  cancellation warning too;
  a Resale Opportunity gets the physical-receipt reminder, plus a check-the-seller warning when its
  seller is ``caution`` (no automatic alert, ADR 0005); an Offer marked personal only says why its
  title is doubtful, when its Source gave the reason (ADR 0114);
- details: the resale item and its Net Margin (amount and percentage of the purchase price, ADR
  0028), or, for a Price Anomaly of an uncurated product, its drop below the recent median and the
  median itself; then any Phase 2 enrichment.

``Formatter.coupon`` renders a Coupon from its facts only (ADR 0070, ADR 0071): the store, the
discount, the code, the minimum purchase, the cap and the validity; ``ended=True`` adds the ended
warning, and a store without a coupon page gives a message without a link.

``Formatter.unchecked_alert`` renders a Subscriber Watch match whose store link was not opened (ADR
0116): the only link in it is the address of the group's public post, written as text.

``Formatter.price_item_warnings`` is the line a personal alert adds to ``alert`` when the post lists
several products and the item of the price was not recognized (ADR 0120).

A **Phase 2** edit calls ``alert`` again with the enrichment (``details``) or ``ended=True`` and
sends the whole new message (ADR 0036). The same inputs always give the same message.

Every Offer and Coupon message also carries its ``AlertFacts`` (ADR 0091): the store, the Offer
price, the Curated Item's expected resale price as the reference, and the Price Anomaly's median.
Every fact is optional: an amount below one minor unit (an Offer at R$ 0,005) or a store id
longer than ``AlertFacts`` takes, which ``AlertFacts`` refuses, is left out of the facts, and the
alert still reaches every Destination as before.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from uirasu.domain.anomaly import PriceAnomaly
from uirasu.domain.classification import Perk
from uirasu.domain.coupon import SAO_PAULO, Coupon
from uirasu.domain.money import MARKET_BR, Market, Money, format_price
from uirasu.domain.niche import UNCATEGORIZED
from uirasu.domain.offer import Offer
from uirasu.domain.resale import ResaleOpportunity
from uirasu.domain.routing import AlertKind
from uirasu.domain.seller import ReliabilityLevel, SellerReliability
from uirasu.domain.shopper_action import STALE_AFTER, ShopperAction
from uirasu.domain.subscriber_watch import SubscriberWatchMatch
from uirasu.domain.unchecked_offer import public_post_url, without_links
from uirasu.domain.watch import WatchMatch
from uirasu.domain.watch_template import WatchTemplate
from uirasu.formatting.catalog import (
    CATALOGS,
    NICHE_TAGS,
    catalog_for,
    check_catalogs,
    phrase,
)
from uirasu.ports.publisher import AlertFacts, AlertMessage

__all__ = ["Formatter", "percent_text", "watch_template_values"]

_SELLER_KEYS = {
    ReliabilityLevel.VERIFIED: "seller_verified",
    ReliabilityLevel.CAUTION: "seller_caution",
    ReliabilityLevel.UNREPORTED: "seller_unreported",
}
_ONE_DECIMAL = Decimal("0.1")
# Store names as people write them; a brand name is the same in every locale.
STORE_NAMES = {
    "mercado_livre": "Mercado Livre",
    "amazon": "Amazon",
    "kabum": "KaBuM!",
    "magalu": "Magalu",
    "shopee": "Shopee",
    "ifood": "iFood",
    "aliexpress": "AliExpress",
    "terabyte": "Terabyte",
    "pichau": "Pichau",
    "nike": "Nike",
    "adidas": "Adidas",
    "netshoes": "Netshoes",
    "centauro": "Centauro",
    "dafiti": "Dafiti",
    "zattini": "Zattini",
    "copag": "Copag",
    "epocacosmeticos": "Época Cosméticos",
    "amobeleza": "Amo Beleza",
    "paguemenos": "Pague Menos",
    "drogasil": "Drogasil",
    "drogaraia": "Droga Raia",
    "casasbahia": "Casas Bahia",
    "pontofrio": "Ponto",
    "extra": "Extra",
    "vivo": "Vivo",
    "asus": "ASUS",
    "telhanorte": "Telhanorte",
    "lojadomecanico": "Loja do Mecânico",
    "nuuvem": "Nuuvem",
    "gigantec": "Gigantec",
    "shopsamsung": "Shop Samsung",
    "motorola": "Motorola",
}


class Formatter:
    """Renders alerts from the text catalogs (``CATALOGS`` unless others are given)."""

    def __init__(
        self,
        catalogs: Mapping[str, Mapping[str, str]] = CATALOGS,
        niche_tags: Mapping[str, Mapping[str, str]] = NICHE_TAGS,
    ) -> None:
        check_catalogs(catalogs)  # an incomplete catalog fails here, not at its first use
        self._catalogs = catalogs
        self._niche_tags = niche_tags

    def alert(
        self,
        offer: Offer,
        *,
        kind: AlertKind,
        link: str,
        seller: SellerReliability | None = None,
        niche: str | None = None,
        resale: ResaleOpportunity | None = None,
        anomaly: PriceAnomaly | None = None,
        watch: WatchMatch | None = None,
        price_bug: bool = False,
        details: Sequence[str] = (),
        ended: bool = False,
        action: ShopperAction | None = None,
    ) -> AlertMessage:
        """The whole message for ``offer`` (Phase 1, or Phase 2 with ``details``/``ended``).

        With ``action`` (ADR 0088) the message links to ``action.url`` and, for an offer seen
        too long ago, warns that the price may have changed.
        """
        self._check_inputs(offer, kind, seller, niche, resale, anomaly, watch, details)
        catalog = catalog_for(offer.market.locale, self._catalogs)
        level = ReliabilityLevel.UNREPORTED if seller is None else seller.level
        warnings: list[str] = []
        lines: list[str] = []
        if kind is AlertKind.POSSIBLE_PRICE_BUG:
            warnings += [phrase(catalog, "price_bug_warning"), phrase(catalog, "physical_receipt")]
        elif price_bug:  # a resale or watch alert for an Offer that is also a Possible Price Bug
            warnings.append(phrase(catalog, "price_bug_warning"))
        if resale is not None:
            warnings.append(phrase(catalog, "physical_receipt"))
            if not resale.automatic_alert:
                warnings.append(phrase(catalog, "resale_manual"))
            lines += self._resale_lines(catalog, resale)
        if anomaly is not None:
            warnings.append(phrase(catalog, "physical_receipt"))
            if not anomaly.automatic_alert:
                warnings.append(phrase(catalog, "resale_manual"))
            lines += [
                phrase(
                    catalog, "anomaly_drop", percent=percent_text(catalog, anomaly.drop_percent)
                ),
                phrase(
                    catalog,
                    "anomaly_median",
                    median=format_price(anomaly.median, offer.market),
                    samples=str(anomaly.samples),
                ),
            ]
        if action is not None and action.is_stale:
            warnings.append(phrase(catalog, "stale_offer"))
        if offer.personal_only_reason is not None:
            warnings.append(phrase(catalog, "doubtful_title", reason=offer.personal_only_reason))
        if watch is not None:
            lines.append(self._watch_line(catalog, watch))
        if ended:
            lines.insert(0, phrase(catalog, "ended"))
        lines += list(details)
        return AlertMessage(
            kind=kind,
            title=offer.title,
            price=format_price(offer.price, offer.market),
            link=link if action is None else action.url,
            coupon=phrase(catalog, "coupon", coupon=offer.coupon) if offer.coupon else None,
            niche=self._niche_tag(offer.market.locale, niche),
            seller=phrase(catalog, _SELLER_KEYS[level]),
            warnings=tuple(warnings),
            details=tuple(lines),
            action=action,
            facts=AlertFacts(
                store=_store_fact(offer.store),
                price=_fact(offer.price),
                reference_price=(
                    None if resale is None else _fact(resale.item.expected_resale_price)
                ),
                median_price=None if anomaly is None else _fact(anomaly.median),
            ),
        )

    def unchecked_alert(
        self,
        match: SubscriberWatchMatch,
        *,
        post_url: str | None,
        now: datetime,
        niche: str | None = None,
        price_bug: bool = False,
    ) -> AlertMessage:
        """The alert for a match known only by the text of its post (ADR 0116).

        It carries no ``link``, so a Publisher has nothing to turn into a button or a preview: the
        preview of the post would show the group's own text, with its affiliate link. Links in the
        title and the coupon are removed for the same reason. It carries no ``facts`` either,
        because no store confirmed any.
        """
        if not isinstance(match, SubscriberWatchMatch):
            raise TypeError(f"expected SubscriberWatchMatch, got {type(match).__name__}.")
        if now.utcoffset() is None:
            raise ValueError("now must be timezone-aware.")
        if match.offer.url is not None:
            raise ValueError("an Offer with a checked link uses the ordinary alert.")
        post = public_post_url(post_url)
        if post is None:
            raise ValueError("post_url must be the address of a public post.")
        title = without_links(match.offer.title)
        if not title:
            raise ValueError("the title holds nothing but links.")
        coupon = without_links(match.offer.coupon or "") or None
        offer = replace(match.offer, title=title, coupon=coupon)
        locale = offer.market.locale
        catalog = catalog_for(locale, self._catalogs)
        warnings = [phrase(catalog, "price_bug_warning")] if price_bug else []
        if now - offer.observed_at > STALE_AFTER:
            warnings.append(phrase(catalog, "stale_offer"))
        warnings.append(phrase(catalog, "unchecked_offer"))
        return AlertMessage(
            kind=AlertKind.WATCH_MATCH,
            title=title,
            price=format_price(offer.price, offer.market),
            link=None,
            coupon=phrase(catalog, "coupon", coupon=coupon) if coupon else None,
            niche=self._niche_tag(locale, niche),
            warnings=tuple(warnings),
            details=(
                self.subscriber_watch_line(replace(match, offer=offer)),
                phrase(catalog, "group_post", post=post),
            ),
        )

    def perk(
        self, perk: Perk, *, link: str, niche: str, market: Market = MARKET_BR
    ) -> AlertMessage:
        """Use the benefit label in the summary line, with no invented price."""
        catalog = catalog_for(market.locale, self._catalogs)
        details = ()
        if perk.valid_until is not None:
            local = perk.valid_until.astimezone(SAO_PAULO)
            details = (
                phrase(
                    catalog,
                    "coupon_valid_until",
                    date=local.strftime("%d/%m"),
                    time=local.strftime("%Hh%M"),
                ),
            )
        return AlertMessage(
            kind=AlertKind.PERK,
            title=perk.title,
            price=phrase(catalog, perk.kind.value),
            link=link,
            niche=self._niche_tag(market.locale, niche),
            details=details,
        )

    def coupon(
        self,
        coupon: Coupon,
        *,
        link: str | None,
        market: Market = MARKET_BR,
        ended: bool = False,
    ) -> AlertMessage:
        """The message of ``coupon``, built from its facts only (ADR 0070, ADR 0071)."""
        if not isinstance(coupon, Coupon):
            raise TypeError(f"expected Coupon, got {type(coupon).__name__}.")
        catalog = catalog_for(market.locale, self._catalogs)
        if isinstance(coupon.discount, Money):
            price = phrase(catalog, "coupon_amount", amount=_short_price(coupon.discount, market))
        else:
            price = phrase(catalog, "coupon_percent", percent=_number(catalog, coupon.discount))
        lines: list[str] = []
        if coupon.minimum is not None:
            lines.append(
                phrase(catalog, "coupon_minimum", minimum=format_price(coupon.minimum, market))
            )
        if coupon.cap is not None:
            lines.append(phrase(catalog, "coupon_cap", cap=format_price(coupon.cap, market)))
        if coupon.valid_until is not None:
            local = coupon.valid_until.astimezone(SAO_PAULO)
            lines.append(
                phrase(
                    catalog,
                    "coupon_valid_until",
                    date=local.strftime("%d/%m"),
                    time=local.strftime("%Hh%M"),
                )
            )
        return AlertMessage(
            kind=AlertKind.COUPON,
            title=phrase(catalog, "coupon_title", store=STORE_NAMES[coupon.store]),
            price=price,
            link=link,
            coupon=phrase(catalog, "coupon", coupon=coupon.code),
            warnings=(phrase(catalog, "coupon_ended"),) if ended else (),
            details=tuple(lines),
            facts=AlertFacts(store=coupon.store),
        )

    @staticmethod
    def _check_inputs(
        offer: Offer,
        kind: AlertKind,
        seller: SellerReliability | None,
        niche: str | None,
        resale: ResaleOpportunity | None,
        anomaly: PriceAnomaly | None,
        watch: WatchMatch | None,
        details: Sequence[str],
    ) -> None:
        if not isinstance(offer, Offer):
            raise TypeError(f"expected Offer, got {type(offer).__name__}.")
        if not isinstance(kind, AlertKind):
            raise TypeError(f"kind must be an AlertKind, got {type(kind).__name__}.")
        if resale is not None and anomaly is not None:
            raise ValueError("an alert is a curated opportunity or a Price Anomaly, not both.")
        found = resale if resale is not None else anomaly
        if watch is not None and found is not None:
            raise ValueError("a Watch Match alert cannot also carry resale or anomaly data.")
        if (kind is AlertKind.RESALE_OPPORTUNITY) != (found is not None):
            raise ValueError(
                "a Resale Opportunity alert needs its ResaleOpportunity or PriceAnomaly, "
                "and only it."
            )
        if (kind is AlertKind.WATCH_MATCH) != (watch is not None):
            raise ValueError("a Watch Match alert needs its WatchMatch, and only it.")
        if found is not None and found.offer != offer:
            raise ValueError("resale must be the opportunity of this Offer.")
        if watch is not None and watch.offer != offer:
            raise ValueError("watch must be the match of this Offer.")
        if seller is not None and not isinstance(seller, SellerReliability):
            raise TypeError(f"seller must be SellerReliability, got {type(seller).__name__}.")
        if isinstance(details, str):
            raise TypeError("details must be a collection of texts, not one string.")
        if niche is not None and not isinstance(niche, str):
            raise TypeError(f"niche must be a Niche id or None, got {type(niche).__name__}.")

    @staticmethod
    def _watch_line(catalog: Mapping[str, str], watch: WatchMatch) -> str:
        return _default_watch_line(catalog, watch.rule.name, watch.rule.max_price, watch.offer)

    def subscriber_watch_line(
        self, match: SubscriberWatchMatch, *, template: WatchTemplate | None = None
    ) -> str:
        """The alert line of a Subscriber Watch match, exactly as its owner receives it.

        ``template`` previews unsaved text; without it the watch's own template is used, and
        with neither (or when a template renders to nothing) the default line of a file Watch
        Rule ("Alerta: <name>", with its ceiling when it has one).
        """
        if not isinstance(match, SubscriberWatchMatch):
            raise TypeError(f"expected SubscriberWatchMatch, got {type(match).__name__}.")
        if template is not None and not isinstance(template, WatchTemplate):
            raise TypeError(f"template must be a WatchTemplate, got {type(template).__name__}.")
        offer = match.offer
        draft = match.watch.draft
        ceiling = draft.criteria.max_price
        # Version 1 accepted ceilings too large for currency formatting.
        # Keep the original amount for matching, but omit it from the alert.
        if ceiling is not None:
            try:
                ceiling.quantized()
            except InvalidOperation:
                ceiling = None
        chosen = template or match.watch.template
        if chosen is not None:
            rendered = chosen.render(watch_template_values(offer, ceiling))
            if rendered:
                return rendered
        catalog = catalog_for(offer.market.locale, self._catalogs)
        return _default_watch_line(catalog, draft.name, ceiling, offer)

    def price_item_warnings(self, offer: Offer) -> tuple[str, ...]:
        """What only a personal alert says of a price read from a list of products (ADR 0120).

        ``alert`` never reads the mark, because its message also goes to the public channels.
        """
        if not offer.price_item_unknown:
            return ()
        return (phrase(catalog_for(offer.market.locale, self._catalogs), "price_item_unknown"),)

    def _niche_tag(self, locale: str, niche: str | None) -> str | None:
        if not niche or niche == UNCATEGORIZED:
            return None
        tag = self._niche_tags.get(locale, {}).get(niche)
        return f"#{tag}" if tag else None

    @staticmethod
    def _resale_lines(catalog: Mapping[str, str], resale: ResaleOpportunity) -> list[str]:
        market = resale.offer.market
        return [
            phrase(catalog, "resale_item", item=resale.item.name),
            phrase(
                catalog,
                "resale_margin",
                amount=format_price(resale.margin.amount, market),
                percent=percent_text(catalog, resale.margin.percent),
            ),
        ]


def _fact(amount: Money) -> Money | None:
    """``amount`` when ``AlertFacts`` accepts it, else None (ADR 0091: facts are optional).

    ``AlertFacts`` stays the only judge of what the Offer Outbox may write (at least one minor
    unit); asking it here keeps one tiny price from stopping the alert for every Destination.
    """
    try:
        AlertFacts(price=amount)
    except ValueError:
        return None
    return amount


def _store_fact(store: str | None) -> str | None:
    """``store`` when ``AlertFacts`` accepts it, else None (ADR 0091: facts are optional)."""
    if store is None:
        return None
    try:
        AlertFacts(store=store)
    except ValueError:
        return None
    return store


def _default_watch_line(
    catalog: Mapping[str, str], name: str, ceiling: Money | None, offer: Offer
) -> str:
    if ceiling is not None:
        return phrase(
            catalog,
            "watch_match_max_price",
            rule=name,
            max_price=format_price(ceiling, offer.market),
        )
    return phrase(catalog, "watch_match", rule=name)


def watch_template_values(offer: Offer, ceiling: Money | None) -> dict[str, str | None]:
    """The allow-listed template fields for ``offer`` (ADR 0077); ``None`` marks a missing value.

    A store without a known display name counts as missing, so internal ids never reach a message.
    """
    if not isinstance(offer, Offer):
        raise TypeError(f"expected Offer, got {type(offer).__name__}.")
    return {
        "product": offer.title,
        "price": format_price(offer.price, offer.market),
        "store": STORE_NAMES.get(offer.store) if offer.store else None,
        "ceiling": None if ceiling is None else format_price(ceiling, offer.market),
    }


def percent_text(catalog: Mapping[str, str], value: Decimal) -> str:
    """``value`` with one decimal place in the catalog's separators (``21,7``, ``1.234,5``)."""
    rounded = value.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)
    if rounded == 0:
        rounded = abs(rounded)  # never "-0,0"
    sign = "-" if rounded < 0 else ""
    whole, fraction = f"{abs(rounded):f}".split(".")
    grouped = f"{int(whole):,}".replace(",", phrase(catalog, "thousands_separator"))
    return f"{sign}{grouped}{phrase(catalog, 'decimal_separator')}{fraction}"


def _number(catalog: Mapping[str, str], value: Decimal) -> str:
    """A number without trailing zeros, in the catalog's decimal separator ("15", "12,5")."""
    text = f"{value.normalize():f}"
    return text.replace(".", catalog["decimal_separator"])


def _short_price(money: Money, market: Market) -> str:
    """A price without cents when it has none ("R$ 30"), else in full ("R$ 30,50")."""
    full = format_price(money, market)
    if money.amount == money.amount.to_integral_value():
        separator = catalog_for(market.locale)["decimal_separator"]
        return full.rsplit(separator, 1)[0]
    return full
