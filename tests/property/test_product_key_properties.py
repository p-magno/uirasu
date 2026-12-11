"""Property-based tests for ProductKey determinism and collision resistance (Hypothesis)."""

from __future__ import annotations

import re

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from uirasu.domain.product_key import (
    ProductKey,
    ProductKeyError,
    ProductKeyKind,
    is_title_signature,
    resolve_product_key,
    title_signature,
)
from uirasu.domain.url import CanonicalUrl

_SIGNATURE_RE = re.compile(r"^[a-z0-9.]+( [a-z0-9.]+)*$")

_WORD = st.from_regex(r"[A-Za-zÀ-ÖØ-öø-ÿ]{2,10}", fullmatch=True)  # letters only, no math signs
_MODEL = st.from_regex(r"[A-Za-z]{1,3}[0-9]{2,5}[A-Za-z]{0,2}", fullmatch=True)
_CAPACITY_UNIT = st.sampled_from(["GB", "TB", "MB", "MHz", "GHz", "Hz", "W", "mAh"])
_CAPACITY = st.builds(lambda n, u: f"{n}{u}", st.integers(1, 4096), _CAPACITY_UNIT)
_TOKEN = st.one_of(_WORD, _MODEL, _CAPACITY)
_TITLE = st.lists(_TOKEN, min_size=1, max_size=8).map(" ".join)


@pytest.mark.property
@given(st.text(max_size=80))
def test_any_text_gives_a_canonical_signature_or_a_clear_error(text: str) -> None:
    try:
        signature = title_signature(text)
    except ProductKeyError:
        return
    assert _SIGNATURE_RE.match(signature)
    tokens = signature.split(" ")
    assert tokens == sorted(tokens)
    assert is_title_signature(signature)
    assert ProductKey(ProductKeyKind.TITLE, signature).value == signature


@pytest.mark.property
@given(_TITLE)
def test_signature_ignores_case_order_and_spacing(title: str) -> None:
    """Whole words may move; a unit is only joined to the number written right before it."""
    try:
        signature = title_signature(title)
    except ProductKeyError:
        return
    assert title_signature(title.upper()) == signature
    assert title_signature("  ".join(reversed(title.split()))) == signature
    assert title_signature(f"🔥 Oferta! {title} - frete grátis") == signature


@pytest.mark.property
@given(
    st.lists(_WORD, min_size=1, max_size=4).map(" ".join),
    st.integers(1, 4096),
    st.integers(1, 4096),
    _CAPACITY_UNIT,
)
def test_different_capacities_never_collide(base: str, first: int, second: int, unit: str) -> None:
    assume(first != second)
    try:
        left = title_signature(f"{base} {first}{unit}")
    except ProductKeyError:  # pragma: no cover - the capacity token alone always identifies
        return
    assert left != title_signature(f"{base} {second}{unit}")


@pytest.mark.property
@given(st.lists(_WORD, min_size=1, max_size=4).map(" ".join), st.integers(1000, 9999))
def test_tier_suffix_never_collides_with_base_model(base: str, model: int) -> None:
    assume(not {"ti", "super"} & set(title_signature(f"{base} x1").split()))
    plain = title_signature(f"{base} RTX {model}")
    assert plain != title_signature(f"{base} RTX {model} Ti")
    assert plain != title_signature(f"{base} RTX {model} Super")


@pytest.mark.property
@given(
    st.from_regex(r"[A-Z0-9]{10}", fullmatch=True),
    st.lists(
        st.tuples(
            st.sampled_from(["utm_source", "tag", "psc", "ref", "fbclid", "linkCode"]),
            st.from_regex(r"[a-z0-9-]{1,8}", fullmatch=True),
        ),
        max_size=4,
    ),
    _TITLE,
)
def test_native_key_is_stable_under_tracking_noise(
    asin: str, params: list[tuple[str, str]], title: str
) -> None:
    clean = CanonicalUrl.parse(f"https://www.amazon.com.br/dp/{asin}")
    query = "&".join(f"{k}={v}" for k, v in params)
    noisy = CanonicalUrl.parse(f"https://amazon.com.br/gp/product/{asin.lower()}?{query}")
    expected = ProductKey(ProductKeyKind.NATIVE, f"amazon:{asin}")
    assert resolve_product_key(url=clean, title=None) == expected
    assert resolve_product_key(url=noisy, title=title) == expected
