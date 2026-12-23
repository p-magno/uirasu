"""Unit tests for routing, the republication policy, and the self-referral guard (issue #24)."""

from __future__ import annotations

from pathlib import Path

import pytest

from uirasu.config import load_config
from uirasu.domain.money import MARKET_BR, MARKET_US
from uirasu.domain.niche import UNCATEGORIZED
from uirasu.domain.routing import (
    ANY_NICHE,
    AffiliateLink,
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
PUBLIC_BR = Destination("public-br", DestinationKind.THIRD_PARTY, "terminal", "br-channel")
URL = CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H?tag=someone-20")
PROMO, BUG, RESALE = AlertKind.PROMOTION, AlertKind.POSSIBLE_PRICE_BUG, AlertKind.RESALE_OPPORTUNITY

ROUTER = Router(
    destinations=(PERSONAL, PUBLIC_HW, PUBLIC_ALL, PUBLIC_BR),
    rules=(
        RoutingRule(MARKET_BR, ANY_NICHE, RESALE, ("resale",)),
        RoutingRule(MARKET_BR, "hardware", PROMO, ("public-hw", "public-all")),
        RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("public-all", "public-br")),
        RoutingRule(MARKET_BR, ANY_NICHE, BUG, ("resale", "public-all")),
    ),
    third_party_sources=frozenset({"official-api"}),
)


def ids(market=MARKET_BR, niche="hardware", kind=PROMO, source="official-api") -> list[str]:  # type: ignore[no-untyped-def]
    return [d.id for d in ROUTER.route(market=market, niche=niche, kind=kind, source=source)]


@pytest.mark.unit
class TestRouting:
    """(Market, Niche, kind) matching, rule order, wildcard niche, no repeats."""

    def test_every_matching_rule_adds_in_order_without_repeats(self) -> None:
        # The hardware rule gives public-hw and public-all; the wildcard rule adds public-br and
        # repeats public-all, which appears once.
        assert ids() == ["public-hw", "public-all", "public-br"]

    def test_wildcard_niche_matches_any_niche(self) -> None:
        assert ids(niche="fashion") == ["public-all", "public-br"]
        assert ids(niche="uncategorized") == ["public-all", "public-br"]
        assert ids(niche="fashion", kind=RESALE) == ["resale"]

    def test_kind_and_market_must_match(self) -> None:
        assert ids(market=MARKET_US) == []
        assert ids(kind=BUG) == ["resale", "public-all"]

    @pytest.mark.parametrize(
        ("kwargs", "error"),
        [
            ({"market": "BR"}, TypeError),
            ({"niche": "Hardware"}, ValueError),
            ({"kind": "promotion"}, TypeError),
            ({"source": "Official API"}, ValueError),
        ],
    )
    def test_route_validates_its_inputs(
        self, kwargs: dict[str, object], error: type[Exception]
    ) -> None:
        base: dict[str, object] = {
            "market": MARKET_BR,
            "niche": "hardware",
            "kind": PROMO,
            "source": "official-api",
        }
        base.update(kwargs)
        with pytest.raises(error):
            ROUTER.route(**base)  # type: ignore[arg-type]

    def test_other_classifications_convert_by_value(self) -> None:
        from uirasu.domain.classification import OfferKind

        kind = AlertKind(OfferKind.POSSIBLE_PRICE_BUG.value)
        assert [
            d.id
            for d in ROUTER.route(market=MARKET_BR, niche="x", kind=kind, source="official-api")
        ] == [
            "resale",
            "public-all",
        ]

    def test_unmatched_alert_goes_nowhere(self) -> None:
        router = Router(
            (PERSONAL,), (RoutingRule(MARKET_BR, "hardware", RESALE, ("resale",)),), frozenset()
        )
        assert router.route(market=MARKET_BR, niche="games", kind=RESALE, source="x") == ()


@pytest.mark.unit
class TestCoupons:
    """A Coupon is its own alert kind, routed by a rule of its own (ADR 0070, ADR 0071)."""

    def test_coupon_kind_has_its_own_value(self) -> None:
        assert AlertKind.COUPON.value == "coupon"

    def test_a_coupon_rule_matches_any_niche(self) -> None:
        coupons = Destination("coupons", DestinationKind.THIRD_PARTY, "terminal", "coupons")
        router = Router(
            destinations=(coupons, PUBLIC_ALL),
            rules=(RoutingRule(MARKET_BR, ANY_NICHE, AlertKind.COUPON, ("coupons",)),),
            third_party_sources=frozenset({"official-api"}),
        )
        routed = router.route(
            market=MARKET_BR, niche=UNCATEGORIZED, kind=AlertKind.COUPON, source="official-api"
        )
        assert [d.id for d in routed] == ["coupons"]

    def test_promotion_rules_do_not_match_a_coupon(self) -> None:
        routed = ROUTER.route(
            market=MARKET_BR, niche=UNCATEGORIZED, kind=AlertKind.COUPON, source="official-api"
        )
        assert routed == ()


@pytest.mark.unit
class TestRepublicationPolicy:
    """Sources that did not opt in never reach third_party Destinations (ADR 0006)."""

    def test_not_opted_in_source_keeps_only_personal_destinations(self) -> None:
        assert ids(source="curated-channel") == []
        assert ids(kind=BUG, source="curated-channel") == ["resale"]
        assert ids(kind=RESALE, source="curated-channel") == ["resale"]

    def test_not_opted_in_source_loses_every_third_party_destination(self) -> None:
        assert ids(niche="fashion", source="curated-channel") == []

    def test_opted_in_source_reaches_third_party_destinations(self) -> None:
        assert ids(kind=BUG, source="official-api") == ["resale", "public-all"]


@pytest.mark.unit
class TestPersonalOnly:
    """An Offer marked personal only never reaches a third_party Destination (ADR 0111)."""

    @staticmethod
    def marked(kind: AlertKind, *, personal_only: bool = True) -> list[str]:
        found = ROUTER.route(
            market=MARKET_BR,
            niche="hardware",
            kind=kind,
            source="official-api",
            great_deal=True,
            personal_only=personal_only,
        )
        return [d.id for d in found]

    def test_an_eligible_source_keeps_only_personal_destinations(self) -> None:
        assert self.marked(BUG) == ["resale"]
        assert self.marked(PROMO) == []
        assert self.marked(BUG, personal_only=False) == ["resale", "public-all"]

    def test_the_policy_says_no_for_a_marked_offer(self) -> None:
        assert ROUTER.republishes("official-api")
        assert not ROUTER.republishes("official-api", personal_only=True)
        assert not ROUTER.republishes("someone-else")

    @pytest.mark.parametrize("mark", [None, 0, "false"])
    def test_the_mark_must_be_a_bool(self, mark: object) -> None:
        with pytest.raises(TypeError, match="personal_only"):
            ROUTER.republishes("official-api", personal_only=mark)  # type: ignore[arg-type]


@pytest.mark.unit
class TestMarkedOnlyRule:
    """A rule for the owner's channel of doubtful Offers, and of nothing else (ADR 0114)."""

    TRIAL = Destination("trial", DestinationKind.PERSONAL, "telegram", "-1001")
    ROUTER = Router(
        destinations=(PERSONAL, PUBLIC_HW, TRIAL),
        rules=(
            RoutingRule(MARKET_BR, "hardware", PROMO, ("public-hw",)),
            RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("trial",), marked_only=True),
            RoutingRule(MARKET_BR, ANY_NICHE, BUG, ("resale",)),
        ),
        third_party_sources=frozenset({"official-api"}),
    )

    def routed(self, *, personal_only: bool, great_deal: bool = False) -> list[str]:
        found = self.ROUTER.route(
            market=MARKET_BR,
            niche="hardware",
            kind=PROMO,
            source="official-api",
            great_deal=great_deal,
            personal_only=personal_only,
        )
        return [d.id for d in found]

    @pytest.mark.parametrize("great_deal", [False, True])
    def test_only_a_marked_offer_matches_it(self, great_deal: bool) -> None:
        assert self.routed(personal_only=True, great_deal=great_deal) == ["trial"]
        assert self.routed(personal_only=False, great_deal=great_deal) == ["public-hw"]

    def test_a_rule_without_it_takes_both(self) -> None:
        rule = RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("resale",))
        assert rule.matches(MARKET_BR, "hardware", PROMO, personal_only=True)
        assert rule.matches(MARKET_BR, "hardware", PROMO)

    def test_matches_checks_the_mark(self) -> None:
        with pytest.raises(TypeError, match="personal_only"):
            self.ROUTER.rules[1].matches(MARKET_BR, "x", PROMO, personal_only=1)  # type: ignore[arg-type]

    def test_a_public_destination_can_never_be_reached_so_it_is_refused(self) -> None:
        rule = RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("resale", "public-hw"), marked_only=True)
        with pytest.raises(ValueError, match=r"marked_only.*public-hw"):
            Router((PERSONAL, PUBLIC_HW), (rule,), frozenset())


@pytest.mark.unit
class TestOneAddressOneAudience:
    """A personal id for a public channel would carry marked Offers there (ADR 0114)."""

    @staticmethod
    def router(*addresses: tuple[DestinationKind, str, str]) -> Router:
        found = tuple(Destination(f"d{n}", *address) for n, address in enumerate(addresses))
        return Router(found, (), frozenset())

    @pytest.mark.parametrize(
        ("public", "personal"),
        [
            ("-1001", "-1001"),
            ("-1001", " -1001 "),
            ("@offers", "@Offers"),
            ("@offers", "offers"),
            (" @offers", "@OFFERS"),
        ],
    )
    def test_a_personal_and_a_public_destination_never_share_a_channel(
        self, public: str, personal: str
    ) -> None:
        one = (DestinationKind.THIRD_PARTY, "telegram", public)
        other = (DestinationKind.PERSONAL, "telegram", personal)
        for order in ((one, other), (other, one)):
            with pytest.raises(ValueError, match=r"'d0' and 'd1'.*same address"):
                self.router(*order)

    def test_other_pairs_are_accepted(self) -> None:
        public, personal = DestinationKind.THIRD_PARTY, DestinationKind.PERSONAL
        self.router((public, "telegram", "-1001"), (personal, "telegram", "-1002"))
        self.router((public, "telegram", "-1001"), (personal, "terminal", "-1001"))
        self.router((public, "telegram", "-1001"), (public, "telegram", "-1001"))
        self.router((personal, "telegram", "7"), (personal, "telegram", "7"))


@pytest.mark.unit
class TestSelfReferralGuard:
    """personal Destinations always get the Canonical URL and refuse Affiliate Links (ADR 0006)."""

    LINK = AffiliateLink("https://www.amazon.com.br/dp/B0BBWH1R8H?tag=mine-20", "amazon")

    def test_personal_destination_gets_the_canonical_url(self) -> None:
        assert link_for(PERSONAL, URL) == "https://www.amazon.com.br/dp/B0BBWH1R8H"

    def test_an_affiliate_link_for_a_personal_destination_is_refused(self) -> None:
        with pytest.raises(SelfReferralError, match="personal"):
            link_for(PERSONAL, URL, self.LINK)

    def test_third_party_destination_uses_the_affiliate_link_when_given(self) -> None:
        assert link_for(PUBLIC_ALL, URL, self.LINK) == self.LINK.url
        assert link_for(PUBLIC_ALL, URL) == "https://www.amazon.com.br/dp/B0BBWH1R8H"

    def test_link_for_checks_its_arguments(self) -> None:
        with pytest.raises(TypeError):
            link_for("resale", URL)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            link_for(PERSONAL, "https://example.com")  # type: ignore[arg-type]
        with pytest.raises(TypeError, match="AffiliateLink"):
            link_for(PUBLIC_ALL, URL, "https://x.example/")  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("url", "program", "message"),
        [
            ("ftp://x.example/a", "amazon", "http"),
            ("http://x.example/a", "amazon", "https"),
            ("https://x.example/a b", "amazon", "http"),
            ("https://", "amazon", "http"),
            (None, "amazon", "http"),
            ("https://x.example/a", "Amazon US", "program"),
        ],
    )
    def test_invalid_affiliate_link(self, url: object, program: str, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            AffiliateLink(url, program)  # type: ignore[arg-type]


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
            ({"great_deals_only": 1}, "great_deals_only"),
            ({"marked_only": 1}, "marked_only"),
            ({"marked_only": True, "kind": AlertKind.COUPON}, "marked_only"),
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
            ({"third_party_sources": b"ab"}, "collection"),
            ({"third_party_sources": {"Official-API"}}, "third_party_sources"),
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
    assert {d.id for d in router.destinations} == {
        "personal-resale",
        "public-general",
        "public-hardware",
    }
    hw = router.route(market=MARKET_BR, niche="hardware", kind=PROMO, source="example")
    assert [d.id for d in hw] == ["public-hardware"]
    great = router.route(
        market=MARKET_BR, niche="hardware", kind=PROMO, source="example", great_deal=True
    )
    assert [d.id for d in great] == ["public-hardware", "public-general"]
    whey = router.route(
        market=MARKET_BR, niche="supplements", kind=PROMO, source="example", great_deal=True
    )
    assert [d.id for d in whey] == ["public-general"]
    bug = router.route(
        market=MARKET_BR, niche="hardware", kind=BUG, source="example", great_deal=True
    )
    assert [d.id for d in bug] == ["personal-resale", "public-general"]
    blocked = router.route(market=MARKET_BR, niche="hardware", kind=PROMO, source="curated-channel")
    assert blocked == ()
    resale = router.route(market=MARKET_BR, niche="games", kind=RESALE, source="curated-channel")
    assert [d.id for d in resale] == ["personal-resale"]


GENERAL = Destination("general", DestinationKind.THIRD_PARTY, "terminal", "general-channel")
GATED = Router(
    destinations=(PUBLIC_HW, GENERAL),
    rules=(
        RoutingRule(MARKET_BR, "hardware", PROMO, ("public-hw",)),
        RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("general",), great_deals_only=True),
    ),
    third_party_sources=frozenset({"official-api"}),
)


def gated(niche: str, *, great_deal: bool, source: str = "official-api") -> list[str]:
    routed = GATED.route(
        market=MARKET_BR, niche=niche, kind=PROMO, source=source, great_deal=great_deal
    )
    return [d.id for d in routed]


@pytest.mark.unit
class TestGreatDealsOnly:
    """ADR 0030: niche channels get every offer; the general channel only Great Deals."""

    def test_an_ordinary_offer_stays_in_its_niche_channel(self) -> None:
        assert gated("hardware", great_deal=False) == ["public-hw"]

    def test_a_great_deal_also_reaches_the_general_channel(self) -> None:
        assert gated("hardware", great_deal=True) == ["public-hw", "general"]

    def test_a_great_deal_of_a_niche_without_its_own_channel_reaches_only_the_general_one(
        self,
    ) -> None:
        assert gated("supplements", great_deal=True) == ["general"]
        assert gated("supplements", great_deal=False) == []

    def test_a_later_confirmation_adds_only_the_general_channel(self) -> None:
        first = set(gated("hardware", great_deal=False))
        assert set(gated("hardware", great_deal=True)) - first == {"general"}

    def test_republication_policy_still_applies_to_great_deals(self) -> None:
        assert gated("hardware", great_deal=True, source="not-opted-in") == []

    def test_matches_also_checks_great_deal(self) -> None:
        rule = RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("general",), great_deals_only=True)
        with pytest.raises(TypeError, match="great_deal"):
            rule.matches(MARKET_BR, "hardware", PROMO, great_deal=1)  # type: ignore[arg-type]

    def test_great_deal_must_be_a_bool(self) -> None:
        with pytest.raises(TypeError, match="great_deal"):
            GATED.route(market=MARKET_BR, niche="hardware", kind=PROMO, source="x", great_deal=1)  # type: ignore[arg-type]


SHOPEE_ROUTER = Router(
    destinations=(PERSONAL, PUBLIC_HW, GENERAL),
    rules=(
        RoutingRule(MARKET_BR, "hardware", PROMO, ("public-hw",)),
        RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("general",), great_deals_only=True),
        RoutingRule(MARKET_BR, ANY_NICHE, BUG, ("resale", "public-hw")),
        RoutingRule(MARKET_BR, ANY_NICHE, BUG, ("general",), great_deals_only=True),
    ),
    third_party_sources=frozenset({"official-api"}),
    single_channel_stores=frozenset({"shopee"}),
)


def single(
    store: str | None, *, great_deal: bool, niche: str = "hardware", kind: AlertKind = PROMO
) -> list[str]:
    routed = SHOPEE_ROUTER.route(
        market=MARKET_BR,
        niche=niche,
        kind=kind,
        source="official-api",
        great_deal=great_deal,
        store=store,
    )
    return [d.id for d in routed]


@pytest.mark.unit
class TestSingleChannelStores:
    """ADR 0063: an Offer of a single-channel store reaches one third-party channel only."""

    def test_a_great_deal_goes_only_to_the_general_channel(self) -> None:
        assert single("shopee", great_deal=True) == ["general"]

    def test_an_ordinary_offer_goes_only_to_its_niche_channel(self) -> None:
        assert single("shopee", great_deal=False) == ["public-hw"]

    def test_other_stores_keep_both_channels(self) -> None:
        assert single("amazon", great_deal=True) == ["public-hw", "general"]
        assert single(None, great_deal=True) == ["public-hw", "general"]

    def test_personal_destinations_are_kept(self) -> None:
        assert single("shopee", great_deal=True, kind=BUG) == ["resale", "general"]

    def test_without_a_general_channel_a_great_deal_stays_in_its_niche_channel(self) -> None:
        router = Router(
            destinations=(PUBLIC_HW,),
            rules=(RoutingRule(MARKET_BR, "hardware", PROMO, ("public-hw",)),),
            third_party_sources=frozenset({"official-api"}),
            single_channel_stores=frozenset({"shopee"}),
        )
        routed = router.route(
            market=MARKET_BR,
            niche="hardware",
            kind=PROMO,
            source="official-api",
            great_deal=True,
            store="shopee",
        )
        assert [d.id for d in routed] == ["public-hw"]

    def test_an_ordinary_offer_prefers_its_niche_rule_over_a_catch_all_rule(self) -> None:
        router = Router(
            destinations=(PUBLIC_ALL, PUBLIC_HW),
            rules=(
                RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("public-all",)),
                RoutingRule(MARKET_BR, "hardware", PROMO, ("public-hw",)),
            ),
            third_party_sources=frozenset({"official-api"}),
            single_channel_stores=frozenset({"shopee"}),
        )
        routed = router.route(
            market=MARKET_BR, niche="hardware", kind=PROMO, source="official-api", store="shopee"
        )
        assert [d.id for d in routed] == ["public-hw"]

    def test_never_more_than_one_third_party_channel(self) -> None:
        router = Router(
            destinations=(PERSONAL, PUBLIC_HW, PUBLIC_BR),
            rules=(
                RoutingRule(MARKET_BR, "hardware", PROMO, ("resale", "public-hw", "public-br")),
            ),
            third_party_sources=frozenset({"official-api"}),
            single_channel_stores=frozenset({"shopee"}),
        )
        routed = router.route(
            market=MARKET_BR, niche="hardware", kind=PROMO, source="official-api", store="shopee"
        )
        assert [d.id for d in routed] == ["resale", "public-hw"]

    def test_is_single_channel(self) -> None:
        assert SHOPEE_ROUTER.is_single_channel("shopee")
        assert not SHOPEE_ROUTER.is_single_channel("amazon")
        assert not SHOPEE_ROUTER.is_single_channel(None)
        assert not GATED.is_single_channel("shopee")  # empty by default

    @pytest.mark.parametrize(
        ("stores", "message"),
        [
            ("shopee", "collection of store ids"),
            (frozenset({"Shopee"}), "single_channel_stores"),
        ],
    )
    def test_invalid_single_channel_stores(self, stores: object, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            Router(
                destinations=(PUBLIC_HW,),
                rules=(),
                third_party_sources=frozenset(),
                single_channel_stores=stores,  # type: ignore[arg-type]
            )

    def test_store_must_be_text_or_none(self) -> None:
        with pytest.raises(TypeError, match="store"):
            SHOPEE_ROUTER.route(
                market=MARKET_BR,
                niche="hardware",
                kind=PROMO,
                source="x",
                store=1,  # type: ignore[arg-type]
            )


COMBO_ROUTER = Router(
    destinations=(
        PERSONAL,
        PUBLIC_HW,
        PUBLIC_BR,
        PUBLIC_ALL,
        Destination("public-hw-twin", DestinationKind.THIRD_PARTY, "terminal", "hw-channel"),
    ),
    rules=(
        RoutingRule(MARKET_BR, "tablets", PROMO, ("public-hw",)),
        RoutingRule(MARKET_BR, "notebooks", PROMO, ("public-br",)),
        RoutingRule(MARKET_BR, "phones", PROMO, ("public-hw-twin",)),
        RoutingRule(MARKET_BR, ANY_NICHE, PROMO, ("public-all",), great_deals_only=True),
    ),
    third_party_sources=frozenset({"official-api"}),
    single_channel_stores=frozenset({"shopee"}),
)


def combo_ids(also: str | None = "tablets", **kwargs: object) -> list[str]:
    routed = COMBO_ROUTER.route(
        market=MARKET_BR,
        niche="notebooks",
        also=also,
        kind=PROMO,
        source="official-api",
        **kwargs,  # type: ignore[arg-type]
    )
    return [d.id for d in routed]


@pytest.mark.unit
class TestComboRouting:
    """A combo of two niches reaches both channels, under the same guards (ADR 0094)."""

    def test_both_niche_channels_in_rule_order(self) -> None:
        assert combo_ids() == ["public-hw", "public-br"]
        assert combo_ids(also=None) == ["public-br"]

    def test_the_general_channel_still_takes_only_great_deals_and_once(self) -> None:
        assert combo_ids(great_deal=True) == ["public-hw", "public-br", "public-all"]

    def test_a_single_channel_store_gets_one_channel(self) -> None:
        assert combo_ids(store="shopee") == ["public-hw"]
        assert combo_ids(store="shopee", great_deal=True) == ["public-all"]

    def test_one_channel_under_two_ids_is_used_once(self) -> None:
        routed = COMBO_ROUTER.route(
            market=MARKET_BR, niche="tablets", also="phones", kind=PROMO, source="official-api"
        )
        assert [d.id for d in routed] == ["public-hw"]

    def test_a_source_that_did_not_opt_in_reaches_no_channel(self) -> None:
        routed = COMBO_ROUTER.route(
            market=MARKET_BR, niche="notebooks", also="tablets", kind=PROMO, source="other"
        )
        assert routed == ()

    def test_the_second_niche_is_validated(self) -> None:
        with pytest.raises(ValueError, match="also"):
            combo_ids(also="Tablets")
