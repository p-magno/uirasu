"""Property tests for the community signal of the Great Deal policy (issue #106)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.great_deal import CommunitySignalRules, SourceComment

pytestmark = pytest.mark.property

T0 = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
RULES = CommunitySignalRules(("comprei", "peguei"), min_purchase_comments=2, window_minutes=15)
TEXTS = st.sampled_from(["comprei", "peguei!", "nao comprei", "acabou", "Comprei 2", "kkk"])
INSIDE = st.builds(
    lambda s, t: SourceComment(T0 + timedelta(seconds=s), t), st.integers(0, 15 * 60), TEXTS
)
OUTSIDE = st.builds(
    lambda s, t: SourceComment(T0 + timedelta(seconds=s), t),
    st.one_of(st.integers(-(10**6), -1), st.integers(15 * 60 + 1, 10**6)),
    TEXTS,
)


@given(st.lists(INSIDE, max_size=20), st.lists(OUTSIDE, max_size=20))
def test_comments_outside_the_window_never_change_the_count(
    inside: list[SourceComment], outside: list[SourceComment]
) -> None:
    assert RULES.purchase_comments(T0, inside + outside) == RULES.purchase_comments(T0, inside)


@given(st.lists(INSIDE, max_size=20), st.permutations(range(20)))
def test_the_order_of_comments_never_matters(inside: list[SourceComment], order: list[int]) -> None:
    shuffled = [inside[i] for i in order if i < len(inside)]
    assert RULES.purchase_comments(T0, shuffled) == RULES.purchase_comments(T0, inside)


@given(st.lists(INSIDE, max_size=20), INSIDE)
def test_one_more_comment_never_lowers_the_count(
    inside: list[SourceComment], extra: SourceComment
) -> None:
    assert RULES.purchase_comments(T0, [*inside, extra]) >= RULES.purchase_comments(T0, inside)
