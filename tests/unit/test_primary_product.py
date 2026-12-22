"""Offline scoring, fallback and comparison guards."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.niche import Niche, RuleNicheClassifier
from uirasu.domain.primary_product import assess

pytestmark = pytest.mark.unit

RULES = RuleNicheClassifier(
    (
        Niche("devices", "Devices", ("notebook",), ("nova",), ("broken",), priority=2),
        Niche("bags", "Bags", ("bolsa",)),
    )
)


@given(
    st.sampled_from(["com", "para", "compatível", "compativel", "inclui", "brinde"]),
    st.text(max_size=32),
)
def test_context_cannot_promote_a_device(marker, tail):
    result = assess(f"Bolsas {marker} notebook {tail}", RULES)
    assert result.assignment.niche == "bags"
    assert result.assignment.reason == "primary keyword 'bolsa' (2 points)"
    assert not result.ambiguous


@pytest.mark.parametrize("title", ["Nova Bolsa", "Bolsa para Notebook", "Notebook broken bolsa"])
def test_product_beats_brand_and_respects_exclusions(title):
    result = assess(title, RULES)
    assert result.assignment.niche == "bags"
    assert not result.ambiguous


@pytest.mark.parametrize(
    ("title", "reason"),
    [
        ("Nova", "no primary keyword"),
        ("Notebook bolsa", "tied keywords"),
        ("Nada", "no primary keyword"),
    ],
)
def test_ambiguous_cases_retain_baseline(title, reason):
    baseline = RULES.classify(title)
    result = assess(title, RULES)
    assert result.ambiguous
    assert result.assignment.niche == baseline.niche
    assert result.assignment.reason == f"{reason}, fallback: {baseline.reason}"


PRODUCTS = RuleNicheClassifier(
    (
        Niche("computers", "Computers", ("notebook",)),
        Niche("pointers", "Pointers", ("mouse",)),
        Niche("offers", "Offers", ("cupom",)),
    )
)


@pytest.mark.parametrize(
    ("title", "niche"),
    [
        ("Mouse incluso com notebook", "computers"),
        ("Mouse gamer inclusa na compra do notebook", "computers"),
        ("Notebook grátis com mouse sem fio", "pointers"),
        ("Mouse de brinde com notebook", "computers"),
        ("Notebook brinde na compra de mouse", "pointers"),
    ],
)
def test_a_leading_bonus_gives_way_to_the_product_after_it(title, niche):
    assert assess(title, PRODUCTS).assignment.niche == niche


@pytest.mark.parametrize(
    "title",
    [
        "Notebook com mouse incluso",
        "Notebook com mouse de brinde",
        "Notebook frete grátis com cupom",
        "Notebook com mouse grátis com cupom",
    ],
)
def test_a_trailing_bonus_or_free_shipping_keeps_the_first_product(title):
    assert assess(title, PRODUCTS).assignment.niche == "computers"
