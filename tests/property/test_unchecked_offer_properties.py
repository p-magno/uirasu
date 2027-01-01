"""Properties of the text a subscriber gets without a checked link (ADR 0116)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.unchecked_offer import public_post_url, same_deal, without_links
from uirasu.domain.url import AFFILIATE_SHORTENER_HOSTS

pytestmark = pytest.mark.property

T0 = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
HOSTS = sorted(AFFILIATE_SHORTENER_HOSTS)
LINKS = st.builds(
    "{}{}{}".format,
    st.sampled_from(["", "http://", "https://", "HTTPS://", "https://www."]),
    st.sampled_from(HOSTS),
    st.sampled_from(["", "/", "/1AbC", "/1AbC?tag=other-20", ":443/x"]),
)
WORDS = st.sampled_from(["Fonte", "Acme", "850W", "VE", "3.1/PCIe", "R$ 399", "Turbo-Drive"])
OFFERS = st.builds(
    lambda words, cents: OfferNormalizer(MARKET_BR).normalize(
        RawOffer(" ".join(words), Decimal(cents).scaleb(-2), "group", T0)
    ),
    st.lists(st.sampled_from(["fonte", "acme", "850w", "750w", "ve"]), min_size=1, max_size=5),
    st.integers(min_value=100, max_value=500),
)


@given(st.lists(st.one_of(WORDS, LINKS, st.text(max_size=8)), max_size=8), st.data())
def test_no_shortener_is_left_and_cleaning_twice_changes_nothing(parts, data) -> None:
    glue = data.draw(st.sampled_from([" ", "\n", "(", ", ", "|", " - "]))
    clean = without_links(glue.join(parts))
    assert "://" not in clean
    assert not any(host in clean.casefold() for host in HOSTS)
    assert without_links(clean) == clean


@given(st.text(max_size=60))
def test_a_post_address_never_carries_anything_else(tail: str) -> None:
    found = public_post_url("https://t.me/canal_exemplo/42" + tail)
    assert found is None or (tail.isascii() and (tail == "" or tail.isdigit()))


@given(OFFERS, OFFERS)
def test_the_same_deal_has_no_order_and_always_the_same_whole_price(one, other) -> None:
    assert same_deal(one, one)
    assert same_deal(one, other) == same_deal(other, one)
    if same_deal(one, other):
        assert int(one.price.amount) == int(other.price.amount)
