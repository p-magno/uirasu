"""A combo names two different niches and never adds a channel a guard forbids (ADR 0094)."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.config import load_config
from uirasu.domain.money import MARKET_BR
from uirasu.domain.routing import AlertKind

pytestmark = pytest.mark.property

CONFIG = load_config(Path(__file__).resolve().parents[2] / "config" / "examples")
RULES = CONFIG.niche_classifier()
ROUTER = CONFIG.router()
PRODUCTS = [keyword for niche in RULES.niches for keyword in niche.combo_keywords]
NICHES = [niche.id for niche in RULES.niches]


@given(st.sampled_from(PRODUCTS), st.sampled_from([" e ", " + ", " & "]), st.sampled_from(PRODUCTS))
def test_a_combo_names_two_different_niches(first: str, joiner: str, second: str) -> None:
    assignment = RULES.classify(f"{first}{joiner}{second}")
    assert assignment.also != assignment.niche


@given(
    st.sampled_from(PRODUCTS),
    st.sampled_from(["com", "para", "brinde", "grátis", "incluso", "c/", "p/"]),
    st.sampled_from(PRODUCTS),
    st.booleans(),
)
def test_a_marked_title_is_never_a_combo(
    first: str, marker: str, second: str, marker_last: bool
) -> None:
    title = f"{first} e {second} {marker}" if marker_last else f"{first} {marker} {second}"
    assert RULES.classify(title).also is None


@given(
    st.sampled_from(NICHES),
    st.sampled_from(NICHES),
    st.booleans(),
    st.sampled_from([None, "shopee", "kabum"]),
)
def test_no_destination_repeats_and_a_single_channel_store_keeps_one(
    niche: str, also: str, great_deal: bool, store: str | None
) -> None:
    routed = ROUTER.route(
        market=MARKET_BR,
        niche=niche,
        also=also,
        kind=AlertKind.PROMOTION,
        source="example",
        great_deal=great_deal,
        store=store,
    )
    assert len({d.id for d in routed}) == len(routed)
    if store == "shopee":
        assert sum(not d.is_personal for d in routed) <= 1
