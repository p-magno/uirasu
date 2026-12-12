"""Property tests for GS1 check digits and GTIN normalization (issue #39)."""

from __future__ import annotations

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from uirasu.domain.gtin import gs1_check_digit, normalize_gtin
from uirasu.domain.product_key import ProductKey, ProductKeyKind

pytestmark = pytest.mark.property

_DIGITS = st.text(alphabet="0123456789", min_size=1, max_size=1)
_BODIES = st.sampled_from([7, 11, 12, 13]).flatmap(
    lambda n: st.text(alphabet="0123456789", min_size=n, max_size=n)
)


def _with_check(body: str) -> str:
    return body + str(gs1_check_digit(body))


@given(_BODIES)
def test_a_barcode_with_its_check_digit_is_valid_or_reserved(body: str) -> None:
    """Either it normalizes to 14 digits or it is refused only for a reserved range."""
    result = normalize_gtin(_with_check(body))
    assert result is None or (
        len(result) == 14 and result.lstrip("0") == _with_check(body).lstrip("0")
    )


_UNRESERVED_PREFIXES = st.sampled_from(["789", "40", "50", "76", "978", "001", "3"])


@given(_UNRESERVED_PREFIXES, st.integers(0, 10**9))
def test_unreserved_barcodes_always_normalize(prefix: str, number: int) -> None:
    """A wrong refusal cannot hide behind the 'or reserved' branch above.

    The prefixes are EAN-13 prefixes outside every reserved range; a body starting with 0 is also
    checked as the UPC-A it is.
    """
    code = _with_check((prefix + str(number).zfill(12))[:12])
    assert normalize_gtin(code) == code.zfill(14)
    if code.startswith("0"):
        assert normalize_gtin(code[1:]) == code.zfill(14)


@given(_BODIES, st.data())
def test_any_single_digit_error_is_detected(body: str, data: st.DataObject) -> None:
    code = _with_check(body)
    position = data.draw(st.integers(0, len(code) - 1))
    replacement = data.draw(_DIGITS)
    assume(replacement != code[position])
    broken = code[:position] + replacement + code[position + 1 :]
    assert gs1_check_digit(broken[:-1]) != int(broken[-1])
    assert normalize_gtin(broken) is None


@given(_BODIES, st.data())
def test_adjacent_swaps_are_detected_unless_digits_differ_by_five(
    body: str, data: st.DataObject
) -> None:
    code = _with_check(body)
    i = data.draw(st.integers(0, len(code) - 2))
    a, b = code[i], code[i + 1]
    assume(a != b and abs(int(a) - int(b)) != 5)
    swapped = code[:i] + b + a + code[i + 2 :]
    assert gs1_check_digit(swapped[:-1]) != int(swapped[-1])


@given(_BODIES)
def test_normalization_is_stable_and_padding_does_not_change_identity(body: str) -> None:
    code = _with_check(body)
    result = normalize_gtin(code)
    assume(result is not None)
    assert normalize_gtin(result) == result
    for width in range(len(code), 15):  # every padding: UPC-A as 13 digits, EAN-8 as 12, ...
        padded = code.zfill(width)
        if len(padded) in (8, 12, 13, 14):
            assert normalize_gtin(padded) == result


@given(_BODIES, st.lists(st.sampled_from([" ", "-"]), max_size=4), st.data())
def test_separators_never_change_the_result(
    body: str, separators: list[str], data: st.DataObject
) -> None:
    code = _with_check(body)
    spaced = code
    for separator in separators:
        at = data.draw(st.integers(1, len(spaced) - 1))
        spaced = spaced[:at] + separator + spaced[at:]
    assert normalize_gtin(spaced) == normalize_gtin(code)


@given(_BODIES)
def test_every_normalized_gtin_is_a_valid_product_key(body: str) -> None:
    result = normalize_gtin(_with_check(body))
    assume(result is not None)
    assert ProductKey(ProductKeyKind.GTIN, result).value == result
