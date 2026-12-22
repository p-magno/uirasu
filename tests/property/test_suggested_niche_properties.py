"""The suggested Niche only fills the gap the rules leave (ADR 0098)."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.niche import UNCATEGORIZED, fill_uncategorized

CLASSIFIER = load_config(DEFAULT_CONFIG).niche_classifier()
IDS = frozenset(n.id for n in CLASSIFIER.niches)
WORDS = st.sampled_from(["SSD", "notebook", "tablet", "e", "gizmo", "zeta", "azul", "com"])
TITLES = st.lists(WORDS, min_size=1, max_size=6).map(" ".join)
SUGGESTIONS = st.one_of(st.none(), st.sampled_from(sorted(IDS)), st.text(max_size=12))


@given(TITLES, SUGGESTIONS)
def test_a_decided_title_never_changes(title: str, suggestion: str | None) -> None:
    assigned = CLASSIFIER.classify(title)
    filled = fill_uncategorized(assigned, suggestion, IDS)
    if not assigned.is_uncategorized:
        assert filled == assigned


@given(TITLES, SUGGESTIONS)
def test_the_result_is_always_a_known_niche_or_uncategorized(
    title: str, suggestion: str | None
) -> None:
    assigned = CLASSIFIER.classify(title)
    filled = fill_uncategorized(assigned, suggestion, IDS)
    assert filled.niche in IDS | {UNCATEGORIZED}
    if assigned.is_uncategorized and suggestion in IDS:
        assert filled.niche == suggestion
