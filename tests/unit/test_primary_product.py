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
