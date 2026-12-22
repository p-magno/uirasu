"""Properties of the Shopee Affiliate Link (ADR 0095)."""

from __future__ import annotations

import asyncio
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.adapters.shopee_affiliator import ShopeeAffiliator
from uirasu.domain.routing import Destination, DestinationKind
from uirasu.domain.url import CanonicalUrl

pytestmark = pytest.mark.property

FAKE_ID = "10000000001"
ids = st.integers(min_value=1, max_value=10**15)
tags = st.from_regex(r"[a-z0-9]{1,50}", fullmatch=True)
words = st.text("abcdefghijklmnopqrstuvwxyz0123456789 &=?#%+-_/:", min_size=1, max_size=20)


@given(shop=ids, item=ids, params=st.dictionaries(words, words, max_size=3), tag=tags)
def test_the_origin_link_decodes_back_to_the_canonical_url(
    shop: int, item: int, params: dict[str, str], tag: str
) -> None:
    query = urlencode({f"q{name}": value for name, value in params.items()})
    url = CanonicalUrl.parse(f"https://shopee.com.br/product/{shop}/{item}?{query}")
    destination = Destination("chan", DestinationKind.THIRD_PARTY, "terminal", "chan", tag)
    link = asyncio.run(ShopeeAffiliator(FAKE_ID).affiliate(url, destination))
    assert link is not None
    sent = parse_qs(urlsplit(link.url).query, strict_parsing=True)
    assert set(sent) == {"origin_link", "affiliate_id", "sub_id"}
    assert sent["origin_link"] == [url.value]
    assert sent["affiliate_id"] == [FAKE_ID]
    assert sent["sub_id"][0].split("-") == [tag, "", "", "", ""]


@given(head=st.text(max_size=20), tail=st.text(max_size=20))
def test_a_tag_with_a_hyphen_is_always_refused(head: str, tail: str) -> None:
    tag = f"{head}-{tail}"
    with pytest.raises(ValueError, match="attribution_tag"):
        Destination("chan", DestinationKind.THIRD_PARTY, "terminal", "chan", tag)
