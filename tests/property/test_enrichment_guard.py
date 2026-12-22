"""Only numbers grounded in the Offer may reach public copy (ADR 0020)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.enrichment.guard import safe_summary

pytestmark = pytest.mark.property


@given(st.integers(min_value=1, max_value=999999))
def test_numeric_tokens(n: int) -> None:
    title = f"Nebula {n}GB"
    assert safe_summary(title, title, "0.99") == title
    assert safe_summary(f"{n}0GB", title, "0.99") is None
    assert safe_summary("0,99", title, "0.99") == "0,99"


@given(st.characters(categories=("Cc", "Cf", "Zl", "Zp")))
def test_control_characters(c: str) -> None:
    assert safe_summary(f"a{c}b", "a", "1") is None
