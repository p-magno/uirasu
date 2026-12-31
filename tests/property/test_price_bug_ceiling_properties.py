"""Property tests for the store ceiling of a Possible Price Bug (ADR 0117)."""

from __future__ import annotations

import unicodedata
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.classification import PriceBugRules, classify_offer
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer

TYPES = ("placa de vídeo", "gabinete", "fonte", "kit ventoinhas")
CEILING = Decimal("5.00")
PLAIN = PriceBugRules(Decimal(90), ("bug",))
RULES = PriceBugRules(
    Decimal(90), ("bug",), store_max_price=(("kabum", CEILING),), expensive_product_types=TYPES
)
cents = st.integers(1, 100_000).map(lambda c: Decimal(c).scaleb(-2))
LINKS = {
    "kabum": "https://www.kabum.com.br/produto/100001",
    "amazon": "https://www.amazon.com.br/dp/B0EXAMPLE1",
    None: "https://example.org/p/123",
}
stores = st.sampled_from(list(LINKS))
named_stores = st.sampled_from(["kabum", "amazon", None])
words = st.text("abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=8)
rest = st.lists(words, max_size=5).map(" ".join)


def offer(title: str, price: Decimal, store: str | None, named: str | None = None) -> Offer:
    """An Offer whose link is of ``store``, from a Source that names ``named``."""
    return OfferNormalizer(MARKET_BR).normalize(
        RawOffer(
            title,
            price,
            "example",
            datetime(2026, 12, 30, tzinfo=UTC),
            url=LINKS[store],
            store=named,
        )
    )


def spelled(phrase: str, upper: bool, accents: bool, separator: str) -> str:
    if not accents:
        folded = unicodedata.normalize("NFKD", phrase)
        phrase = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return (phrase.upper() if upper else phrase).replace(" ", separator)


@pytest.mark.property
@given(
    kind=st.sampled_from(TYPES),
    upper=st.booleans(),
    accents=st.booleans(),
    separator=st.sampled_from([" ", "-", "  "]),
    after=rest,
    price=cents,
    store=stores,
    named=named_stores,
)
def test_a_name_that_starts_with_a_type_is_flagged_only_at_its_store_ceiling(
    kind: str,
    upper: bool,
    accents: bool,
    separator: str,
    after: str,
    price: Decimal,
    store: str | None,
    named: str | None,
) -> None:
    title = f"{spelled(kind, upper, accents, separator)} {after}"
    by_ceiling = store == "kabum" and price <= CEILING
    sold = offer(title, price, store, named)
    plain = classify_offer(sold, PLAIN).is_possible_price_bug
    result = classify_offer(sold, RULES)
    assert result.is_possible_price_bug == (plain or by_ceiling)


@pytest.mark.property
@given(
    before=words.filter(lambda w: w not in {"gabinete", "fonte", "bug"}),
    kind=st.sampled_from(TYPES),
    price=cents,
)
def test_any_other_word_before_the_type_keeps_the_ceiling_out(
    before: str, kind: str, price: Decimal
) -> None:
    named = offer(f"{before} {kind}", price, "kabum")
    assert classify_offer(named, RULES) == classify_offer(named, PLAIN)


@pytest.mark.property
@given(title=st.text(min_size=1, max_size=60), price=cents, store=stores)
def test_the_ceiling_never_removes_a_flag_and_never_acts_above_it(
    title: str, price: Decimal, store: str | None
) -> None:
    try:
        named = offer(title, price, store)
    except ValueError:
        return  # no name or no Product Key: the engine never gets this Offer
    plain, result = classify_offer(named, PLAIN), classify_offer(named, RULES)
    assert result.is_possible_price_bug >= plain.is_possible_price_bug
    if price > CEILING or store != "kabum":
        assert result == plain
