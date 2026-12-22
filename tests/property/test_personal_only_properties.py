"""Whatever the rules, a marked Offer never routes to a public Destination (ADR 0111)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import MARKET_BR
from uirasu.domain.routing import AlertKind, Destination, DestinationKind, Router, RoutingRule

pytestmark = pytest.mark.property

NICHES = ("hardware", "fashion")
IDS = tuple(f"d{n}" for n in range(5))


@st.composite
def routers(draw: st.DrawFn) -> Router:
    destinations = tuple(
        Destination(name, draw(st.sampled_from(DestinationKind)), "terminal", name) for name in IDS
    )
    rule = st.builds(
        RoutingRule,
        market=st.just(MARKET_BR),
        niche=st.sampled_from(("*", *NICHES)),
        kind=st.sampled_from(AlertKind),
        destinations=st.lists(st.sampled_from(IDS), min_size=1, unique=True).map(tuple),
        great_deals_only=st.booleans(),
    )
    return Router(
        destinations,
        tuple(draw(st.lists(rule, max_size=8))),
        frozenset(draw(st.sets(st.sampled_from(("one", "two"))))),
        frozenset(draw(st.sets(st.sampled_from(("shopee", "amazon"))))),
    )


@given(
    router=routers(),
    kind=st.sampled_from(AlertKind),
    niche=st.sampled_from(NICHES),
    also=st.sampled_from((None, *NICHES)),
    source=st.sampled_from(("one", "two")),
    store=st.sampled_from((None, "shopee", "amazon")),
    great_deal=st.booleans(),
)
def test_a_marked_offer_gets_exactly_the_personal_destinations_of_the_same_offer(
    router: Router,
    kind: AlertKind,
    niche: str,
    also: str | None,
    source: str,
    store: str | None,
    great_deal: bool,
) -> None:
    asked = {
        "market": MARKET_BR,
        "niche": niche,
        "kind": kind,
        "source": source,
        "great_deal": great_deal,
        "store": store,
        "also": also,
    }
    marked = router.route(**asked, personal_only=True)  # type: ignore[arg-type]
    assert all(d.is_personal for d in marked)
    assert not router.republishes(source, personal_only=True)
    assert set(marked) == {d for d in router.route(**asked) if d.is_personal}  # type: ignore[arg-type]
