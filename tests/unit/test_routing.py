"""Unit tests for routing, the republication policy, and the self-referral guard (issue #24)."""

from __future__ import annotations

from pathlib import Path

import pytest

from uirasu.config import load_config
from uirasu.domain.money import MARKET_BR, MARKET_US
from uirasu.domain.routing import (
    ANY_NICHE,
    AlertKind,
    Destination,
    DestinationKind,
    Router,
    RoutingRule,
    SelfReferralError,
    link_for,
)
from uirasu.domain.url import CanonicalUrl

EXAMPLES = Path(__file__).resolve().parents[2] / "config" / "examples"
PERSONAL = Destination("resale", DestinationKind.PERSONAL, "terminal", "radar")
PUBLIC_HW = Destination("public-hw", DestinationKind.THIRD_PARTY, "terminal", "hw-channel")
PUBLIC_ALL = Destination("public-all", DestinationKind.THIRD_PARTY, "terminal", "all-channel")
URL = CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H?tag=someone-20")
PROMO, BUG, RESALE = AlertKind.PROMOTION, AlertKind.POSSIBLE_PRICE_BUG, AlertKind.RESALE_OPPORTUNITY

ROUTER = Router(
    destinations=(PERSONAL, PUBLIC_HW, PUBLIC_ALL),
    rules=(
        RoutingRule(MARKET_BR, ANY_NICHE, RESALE, ("resale",)),
        RoutingRule(MARKET_BR, "hardware", PROMO, ("public-hw", "public-all")),
        RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("public-all",)),
        RoutingRule(MARKET_BR, ANY_NICHE, BUG, ("resale", "public-all")),
    ),
    third_party_sources=frozenset({"official-api"}),
)


def ids(market=MARKET_BR, niche="hardware", kind=PROMO, source="official-api") -> list[str]:  # type: ignore[no-untyped-def]
    return [d.id for d in ROUTER.route(market=market, niche=niche, kind=kind, source=source)]


@pytest.mark.unit
class TestRouting:
    """(Market, Niche, kind) matching, rule order, wildcard niche, no repeats."""

    def test_specific_and_wildcard_rules_in_order_without_repeats(self) -> None:
        assert ids() == ["public-hw", "public-all"]

    def test_wildcard_niche_matches_any_niche(self) -> None:
        assert ids(niche="fashion") == ["public-all"]
        assert ids(niche="fashion", kind=RESALE) == ["resale"]

    def test_kind_and_market_must_match(self) -> None:
        assert ids(market=MARKET_US) == []
        assert ids(kind=BUG) == ["resale", "public-all"]

    def test_unmatched_alert_goes_nowhere(self) -> None:
        router = Router(
            (PERSONAL,), (RoutingRule(MARKET_BR, "hardware", RESALE, ("resale",)),), frozenset()
        )
        assert router.route(market=MARKET_BR, niche="games", kind=RESALE, source="x") == ()


@pytest.mark.unit
class TestRepublicationPolicy:
    """Sources that did not opt in never reach third_party Destinations (ADR 0006)."""

    def test_not_opted_in_source_keeps_only_personal_destinations(self) -> None:
        assert ids(source="curated-channel") == []
        assert ids(kind=BUG, source="curated-channel") == ["resale"]
        assert ids(kind=RESALE, source="curated-channel") == ["resale"]

    def test_opted_in_source_reaches_third_party_destinations(self) -> None:
        assert ids(kind=BUG, source="official-api") == ["resale", "public-all"]


@pytest.mark.unit
class TestSelfReferralGuard:
    """personal Destinations always get the Canonical URL and reject any Affiliator (ADR 0006)."""

    def affiliate(self, url: CanonicalUrl) -> str:
        return f"{url.value}?tag=mine-20"

    def test_personal_destination_gets_the_canonical_url(self) -> None:
        assert link_for(PERSONAL, URL) == "https://www.amazon.com.br/dp/B0BBWH1R8H"

    def test_affiliator_for_a_personal_destination_is_refused(self) -> None:
        calls: list[CanonicalUrl] = []

        def spy(url: CanonicalUrl) -> str:
            calls.append(url)
            return "affiliated"

        with pytest.raises(SelfReferralError, match="personal"):
            link_for(PERSONAL, URL, spy)
        assert calls == []  # the Affiliator is never even invoked

    def test_third_party_destination_uses_the_affiliator_when_given(self) -> None:
        assert link_for(PUBLIC_ALL, URL, self.affiliate) == (
            "https://www.amazon.com.br/dp/B0BBWH1R8H?tag=mine-20"
        )
        assert link_for(PUBLIC_ALL, URL) == "https://www.amazon.com.br/dp/B0BBWH1R8H"

    def test_link_for_checks_its_arguments(self) -> None:
        with pytest.raises(TypeError):
            link_for("resale", URL)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            link_for(PERSONAL, "https://example.com")  # type: ignore[arg-type]


@pytest.mark.unit
class TestValidation:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"id": "Resale"}, "id"),
            ({"kind": "personal"}, "kind"),
            ({"publisher": ""}, "publisher"),
            ({"target": " "}, "target"),
        ],
    )
    def test_invalid_destination(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "id": "resale",
            "kind": DestinationKind.PERSONAL,
            "publisher": "terminal",
            "target": "radar",
        }
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            Destination(**base)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"market": "BR"}, "market"),
            ({"niche": "Bad Niche"}, "niche"),
            ({"kind": "promotion"}, "kind"),
            ({"destinations": ()}, "at least one destination"),
            ({"destinations": "resale"}, "not one string"),
            ({"destinations": ("resale", "resale")}, "twice"),
            ({"destinations": ("Bad",)}, "destinations"),
        ],
    )
    def test_invalid_rule(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "market": MARKET_BR,
            "niche": ANY_NICHE,
            "kind": PROMO,
            "destinations": ("resale",),
        }
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            RoutingRule(**base)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"destinations": (PERSONAL, PERSONAL)}, "unique"),
            ({"destinations": ("resale",)}, "Destination values"),
            ({"rules": ("rule",)}, "RoutingRule values"),
            ({"rules": (RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("nowhere",)),)}, "unknown"),
            ({"third_party_sources": "official-api"}, "collection"),
        ],
    )
    def test_invalid_router(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {
            "destinations": (PERSONAL,),
            "rules": (),
            "third_party_sources": frozenset(),
        }
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            Router(**base)  # type: ignore[arg-type]


@pytest.mark.unit
def test_router_from_the_example_configuration_has_no_hardcoded_destinations() -> None:
    router = load_config(EXAMPLES).router()
    assert {d.id for d in router.destinations} == {"personal-resale", "public-hardware"}
    hw = router.route(market=MARKET_BR, niche="hardware", kind=PROMO, source="example")
    assert [d.id for d in hw] == ["public-hardware"]
    blocked = router.route(market=MARKET_BR, niche="hardware", kind=PROMO, source="curated-channel")
    assert blocked == ()
    resale = router.route(market=MARKET_BR, niche="games", kind=RESALE, source="curated-channel")
    assert [d.id for d in resale] == ["personal-resale"]
