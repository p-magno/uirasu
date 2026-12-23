"""Destinations, Routing Rules, republication policy, and the self-referral guard (ADR 0006, 0010).

A **Destination** is either ``personal`` (the owner's resale radar) or ``third_party`` (public
channels and community groups). A **Routing Rule** sends an alert of a ``(Market, Niche, kind)`` to
one or more Destinations; ``*`` matches any Niche. Every matching rule applies, so a niche channel
receives every Offer of its niche. A rule can be **great deals only** (ADR 0030): it applies only
when the caller says the Offer is a **Great Deal**, which is how a general channel (a ``*`` rule)
receives only the very good deals of every niche. A rule can also be **marked only** (ADR 0114): it
applies only to an Offer marked ``personal_only``, which gives the owner a channel with the doubtful
Offers and nothing else. No Destination is hardcoded: they all come from
``routing.toml``. A combo of two main products (ADR 0094) matches the rules of both Niches, and a
channel reached by both gets it once.

A **Single-Channel Store** (ADR 0063) is a store whose affiliate rules forbid the same Offer in two
channels for the same audience (Shopee): its Great Deals reach only the great-deals-only
Destinations (or the niche channel when there is none) and its other Offers only their niche
channel; personal Destinations are not an audience and are kept.

These guards are enforced here, in the domain, so no adapter can skip them:

- **Republication policy:** offers from a Source that is not eligible (``sources.toml``) are never
  routed to ``third_party`` Destinations.
- **Personal only:** an Offer marked ``personal_only`` (ADR 0111) is never routed to a
  ``third_party`` Destination, whatever its Source and the rules.
- **One audience per address:** a ``personal`` and a ``third_party`` Destination with the same
  publisher and target are refused (ADR 0114), or a marked Offer would reach the public channel.
- **Self-referral guard:** a ``personal`` Destination always receives the Canonical URL; passing an
  Affiliate Link for it raises ``SelfReferralError``, since that would be a self-referral and can
  get an affiliate account banned. The Affiliator is asynchronous (ADR 0035), so callers get the
  link through ``uirasu.ports.affiliator.publishable_link``, which never calls an Affiliator for a
  personal Destination.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from uirasu.domain.money import Market
from uirasu.domain.url import CanonicalUrl

__all__ = [
    "ANY_NICHE",
    "AffiliateLink",
    "AlertKind",
    "Destination",
    "DestinationKind",
    "Router",
    "RoutingRule",
    "SelfReferralError",
    "link_for",
    "mixed_audience",
]

ANY_NICHE = "*"
_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
# No hyphen: Shopee splits its sub_id on it (ADR 0095).
_ATTRIBUTION_TAG_RE = re.compile(r"[a-z0-9]{1,50}")


class DestinationKind(StrEnum):
    """Who owns the audience of a Destination."""

    PERSONAL = "personal"
    THIRD_PARTY = "third_party"


class AlertKind(StrEnum):
    """What an alert is about: the classification routing rules match on."""

    PROMOTION = "promotion"
    POSSIBLE_PRICE_BUG = "possible_price_bug"
    RESALE_OPPORTUNITY = "resale_opportunity"
    WATCH_MATCH = "watch_match"
    COUPON = "coupon"
    PERK = "perk"


@dataclass(frozen=True, slots=True)
class AffiliateLink:
    """A monetized link an Affiliator built from a Canonical URL, for third-party Destinations."""

    url: str
    program: str

    def __post_init__(self) -> None:
        if not isinstance(self.url, str) or not re.fullmatch(r"https://[^\s/]+\S*", self.url):
            raise ValueError(f"url must be an https link without spaces, got {self.url!r}.")
        _identifier(self.program, "program")


class SelfReferralError(Exception):
    """An Affiliator was about to be applied to a ``personal`` Destination (ADR 0006)."""


def _identifier(value: object, what: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise ValueError(f"{what} must be a lowercase identifier, got {value!r}.")
    return value


@dataclass(frozen=True, slots=True)
class Destination:
    """Where alerts are published: ownership, Publisher plugin, and the address it understands."""

    id: str
    kind: DestinationKind
    publisher: str
    target: str
    attribution_tag: str | None = None

    def __post_init__(self) -> None:
        _identifier(self.id, "id")
        if not isinstance(self.kind, DestinationKind):
            raise ValueError(f"kind must be a DestinationKind, got {self.kind!r}.")
        _identifier(self.publisher, "publisher")
        if not isinstance(self.target, str) or not self.target.strip():
            raise ValueError("target must be a non-empty string.")
        tag = self.attribution_tag
        if tag is not None and not (isinstance(tag, str) and _ATTRIBUTION_TAG_RE.fullmatch(tag)):
            raise ValueError(f"attribution_tag must be lowercase letters and digits, got {tag!r}.")

    @property
    def is_personal(self) -> bool:
        return self.kind is DestinationKind.PERSONAL

    @property
    def address(self) -> tuple[str, str]:
        """Where it delivers, for comparing two Destinations: ``@Offers`` and ``offers`` are one.

        A channel's name and its number are different texts, so this cannot tell they are one.
        """
        return (self.publisher, self.target.strip().removeprefix("@").casefold())


def mixed_audience(destinations: Iterable[Destination]) -> tuple[Destination, Destination] | None:
    """The first two Destinations with one address, one personal and one public (ADR 0114).

    An Offer marked ``personal_only`` would reach the public channel through the personal id.
    """
    first: dict[tuple[tuple[str, str], bool], Destination] = {}
    for destination in destinations:
        other = first.get((destination.address, not destination.is_personal))
        if other is not None:
            return other, destination
        first.setdefault((destination.address, destination.is_personal), destination)
    return None


@dataclass(frozen=True, slots=True)
class RoutingRule:
    """Sends alerts of ``(market, niche, kind)`` to Destinations; ``*`` matches any Niche."""

    market: Market
    niche: str
    kind: AlertKind
    destinations: tuple[str, ...]
    great_deals_only: bool = False
    marked_only: bool = False  # only Offers marked ``personal_only`` (ADR 0114)

    def __post_init__(self) -> None:
        if not isinstance(self.market, Market):
            raise ValueError("market must be a Market.")
        if not isinstance(self.great_deals_only, bool):
            raise ValueError("great_deals_only must be a bool.")
        if not isinstance(self.marked_only, bool):
            raise ValueError("marked_only must be a bool.")
        if self.marked_only and self.kind is AlertKind.COUPON:
            raise ValueError("marked_only never matches a coupon: only an Offer has the mark.")
        if self.niche != ANY_NICHE:
            _identifier(self.niche, "niche")
        if not isinstance(self.kind, AlertKind):
            raise ValueError(f"kind must be an AlertKind, got {self.kind!r}.")
        if isinstance(self.destinations, str):
            raise ValueError("destinations must be a collection of ids, not one string.")
        ids = tuple(self.destinations)
        if not ids:
            raise ValueError("a rule needs at least one destination.")
        for destination in ids:
            _identifier(destination, "destinations")
        if len(set(ids)) != len(ids):
            raise ValueError("a rule lists a destination twice.")
        object.__setattr__(self, "destinations", ids)

    def matches(
        self,
        market: Market,
        niche: str,
        kind: AlertKind,
        *,
        great_deal: bool = False,
        personal_only: bool = False,
    ) -> bool:
        if not isinstance(great_deal, bool):
            raise TypeError(f"great_deal must be a bool, got {type(great_deal).__name__}.")
        if not isinstance(personal_only, bool):
            raise TypeError(f"personal_only must be a bool, got {type(personal_only).__name__}.")
        return (
            self.market == market
            and self.kind is kind
            and (self.niche == ANY_NICHE or self.niche == niche)
            and (kind is AlertKind.PERK or great_deal or not self.great_deals_only)
            and (personal_only or not self.marked_only)
        )


@dataclass(frozen=True, slots=True)
class Router:
    """Routes alerts to Destinations, applying the republication policy."""

    destinations: tuple[Destination, ...]
    rules: tuple[RoutingRule, ...]
    third_party_sources: frozenset[str]
    single_channel_stores: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        destinations = tuple(self.destinations)
        rules = tuple(self.rules)
        if not all(isinstance(d, Destination) for d in destinations):
            raise ValueError("destinations must contain Destination values.")
        if not all(isinstance(r, RoutingRule) for r in rules):
            raise ValueError("rules must contain RoutingRule values.")
        ids = [d.id for d in destinations]
        if len(set(ids)) != len(ids):
            raise ValueError("destination ids must be unique.")
        if (mixed := mixed_audience(destinations)) is not None:
            one, other = mixed
            raise ValueError(
                f"destinations {one.id!r} and {other.id!r} have the same address, one personal"
                " and one public."
            )
        known = set(ids)
        public = {d.id for d in destinations if not d.is_personal}
        for rule in rules:
            unknown = [d for d in rule.destinations if d not in known]
            if unknown:
                raise ValueError(f"a rule names unknown destinations: {unknown}.")
            if rule.marked_only and (never := sorted(public.intersection(rule.destinations))):
                raise ValueError(f"a marked_only rule names public destinations: {never}.")
        if isinstance(self.third_party_sources, str | bytes):
            raise ValueError("third_party_sources must be a collection of Source ids.")
        sources = frozenset(self.third_party_sources)
        for source in sources:
            _identifier(source, "third_party_sources")
        if isinstance(self.single_channel_stores, str | bytes):
            raise ValueError("single_channel_stores must be a collection of store ids.")
        stores = frozenset(self.single_channel_stores)
        for store in stores:
            _identifier(store, "single_channel_stores")
        object.__setattr__(self, "destinations", destinations)
        object.__setattr__(self, "rules", rules)
        object.__setattr__(self, "third_party_sources", sources)
        object.__setattr__(self, "single_channel_stores", stores)

    def is_single_channel(self, store: str | None) -> bool:
        """Whether an Offer of ``store`` may reach only one third-party channel (ADR 0063)."""
        return store is not None and store in self.single_channel_stores

    def republishes(self, source: str, *, personal_only: bool = False) -> bool:
        """Whether an Offer of ``source`` may reach ``third_party`` Destinations at all.

        Never when the Offer is marked ``personal_only`` (ADR 0111). Every step that picks a
        Destination without ``route`` must ask here.
        """
        if not isinstance(personal_only, bool):
            raise TypeError(f"personal_only must be a bool, got {type(personal_only).__name__}.")
        return source in self.third_party_sources and not personal_only

    def route(
        self,
        *,
        market: Market,
        niche: str,
        kind: AlertKind,
        source: str,
        great_deal: bool = False,
        store: str | None = None,
        also: str | None = None,
        personal_only: bool = False,
    ) -> tuple[Destination, ...]:
        """Destinations for an alert, in rule order, without repeats.

        ``third_party`` Destinations are dropped when ``source`` is not eligible for republication
        or the Offer is ``personal_only`` (``republishes``).
        Every matching rule contributes (a specific niche rule adds to a ``*`` rule); a great-deals
        rule contributes only when ``great_deal`` is true (ADR 0030). When a Great Deal is confirmed
        later (the community signal), routing again with ``great_deal=True`` gives the Destinations
        it adds. For a Single-Channel Store (ADR 0063), at most one third-party Destination is kept:
        the first of a great-deals-only rule, otherwise the first of a rule of this very Niche,
        otherwise the first one routed. ``also`` is the second Niche of a combo (ADR 0094): its
        rules apply too, and two Destinations with the same publisher and target count as one.
        """
        if not isinstance(great_deal, bool):
            raise TypeError(f"great_deal must be a bool, got {type(great_deal).__name__}.")
        if not isinstance(market, Market):
            raise TypeError(f"market must be a Market, got {type(market).__name__}.")
        _identifier(niche, "niche")
        if also is not None:
            _identifier(also, "also")
        niches = (niche,) if also is None else (niche, also)
        if not isinstance(kind, AlertKind):
            raise TypeError(
                f"kind must be an AlertKind, got {type(kind).__name__}; convert other "
                "classifications with AlertKind(value)."
            )
        _identifier(source, "source")
        if store is not None and not isinstance(store, str):
            raise TypeError(f"store must be text or None, got {type(store).__name__}.")
        by_id = {d.id: d for d in self.destinations}
        republish = self.republishes(source, personal_only=personal_only)
        chosen: list[Destination] = []
        great_only: list[Destination] = []  # third-party, from great-deals-only rules
        in_niche: list[Destination] = []  # third-party, from rules of this very niche
        for rule in self.rules:
            if not any(
                rule.matches(market, n, kind, great_deal=great_deal, personal_only=personal_only)
                for n in niches
            ):
                continue
            for destination_id in rule.destinations:
                destination = by_id[destination_id]
                if not (destination.is_personal or republish):
                    continue
                if also is not None and any(
                    d != destination
                    and (d.publisher, d.target.strip())
                    == (destination.publisher, destination.target.strip())
                    for d in chosen
                ):
                    continue  # one channel under two ids never gets the combo twice
                if destination not in chosen:
                    chosen.append(destination)
                if destination.is_personal:
                    continue
                if rule.great_deals_only:
                    great_only.append(destination)
                elif rule.niche != ANY_NICHE:
                    in_niche.append(destination)
        if self.is_single_channel(store):
            public = [d for d in chosen if not d.is_personal]
            keep = (great_only or in_niche or public)[:1]
            chosen = [d for d in chosen if d.is_personal or d in keep]
        return tuple(chosen)


def link_for(
    destination: Destination,
    url: CanonicalUrl,
    affiliate_link: AffiliateLink | None = None,
) -> str:
    """The link to publish for ``destination``.

    A ``personal`` Destination always gets the Canonical URL; an Affiliate Link for it raises
    ``SelfReferralError`` (ADR 0006). A ``third_party`` Destination gets the Affiliate Link when
    one is given, otherwise the Canonical URL.
    """
    if not isinstance(destination, Destination):
        raise TypeError(f"expected Destination, got {type(destination).__name__}.")
    if not isinstance(url, CanonicalUrl):
        raise TypeError(f"expected CanonicalUrl, got {type(url).__name__}.")
    if affiliate_link is not None and not isinstance(affiliate_link, AffiliateLink):
        raise TypeError(f"expected AffiliateLink or None, got {type(affiliate_link).__name__}.")
    if destination.is_personal:
        if affiliate_link is not None:
            raise SelfReferralError(
                f"destination {destination.id!r} is personal: it never gets an Affiliate Link."
            )
        return url.value
    return url.value if affiliate_link is None else affiliate_link.url
