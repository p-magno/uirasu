"""Unit tests for GS1 barcode validation and normalization (issue #39)."""

from __future__ import annotations

import pytest

from uirasu.domain.gtin import gs1_check_digit, normalize_gtin


@pytest.mark.unit
class TestCheckDigit:
    @pytest.mark.parametrize(
        ("body", "digit"),
        [
            ("400638133393", 1),  # EAN-13
            ("03600029145", 2),  # UPC-A
            ("9638507", 4),  # EAN-8
            ("1001234567890", 2),  # GTIN-14
            ("978030640615", 7),  # ISBN-13
            ("000000000000", 0),
            ("789100010010", 3),
            ("400638133394", 8),
            ("789100010011", 0),  # a check digit of 0, not 10
        ],
    )
    def test_known_barcodes(self, body: str, digit: int) -> None:
        assert gs1_check_digit(body) == digit

    @pytest.mark.parametrize("body", ["", "12a4", "".join(map(chr, (0xFF11, 0xFF12))), None])
    def test_body_must_be_ascii_digits(self, body: object) -> None:
        with pytest.raises(ValueError, match="ASCII digits"):
            gs1_check_digit(body)  # type: ignore[arg-type]


@pytest.mark.unit
class TestNormalize:
    @pytest.mark.parametrize(
        ("raw", "gtin14"),
        [
            ("4006381333931", "04006381333931"),  # EAN-13
            ("04006381333931", "04006381333931"),  # the same as GTIN-14
            ("036000291452", "00036000291452"),  # UPC-A
            ("96385074", "00000096385074"),  # EAN-8
            ("10012345678902", "10012345678902"),  # a case of 10012345678902's units
            ("978-0-306-40615-7", "09780306406157"),  # ISBN with hyphens
            (" 7891000100103 ", "07891000100103"),  # a Brazilian EAN-13 with spaces
            ("789 1000 100 103", "07891000100103"),
        ],
    )
    def test_valid_barcodes_become_gtin14(self, raw: str, gtin14: str) -> None:
        assert normalize_gtin(raw) == gtin14

    @pytest.mark.parametrize(
        "raw",
        [
            "4006381333932",  # wrong check digit
            "400638133393",  # 12 digits, wrong check digit
            "12345",  # wrong length
            "123456789012345",  # 15 digits
            "40063813339a1",
            "".join(chr(0xFF10 + int(d)) for d in "4006381333931"),  # full-width digits
            "",
            "00000000000000",  # all zeros
            "0000000000000",
        ],
    )
    def test_invalid_barcodes_are_none(self, raw: str) -> None:
        assert normalize_gtin(raw) is None

    @pytest.mark.parametrize(
        "body",
        [
            "020000000000",  # EAN-13 prefix 02: restricted to a region
            "040000000000",  # 04: restricted to one company
            "050000000000",  # 05: coupons
            "200000000000",  # 2: in-store numbers (weighed products)
            "291234567890",
            "980000000000",  # refund receipts
            "984000000000",
            "990000000000",  # coupons
            "0200000",  # EAN-8 prefix 0: restricted
            "2123456",  # EAN-8 prefix 2: restricted
            "9001234567890",  # GTIN-14 indicator 9: variable measure
            "977123456700",  # ISSN: every issue of a magazine shares it
            "1000000000000",  # GTIN-14 on the all-zero base
            "1000000200000",  # GTIN-14 on a reserved EAN-8 (prefix 2)
            "1000002123456",
            "1020000000000",  # GTIN-14 on a reserved EAN-13 (prefix 02)
        ],
    )
    def test_store_internal_and_coupon_numbers_are_none(self, body: str) -> None:
        raw = body + str(gs1_check_digit(body))
        assert normalize_gtin(raw) is None

    @pytest.mark.parametrize(
        "body",
        [
            "030000000000",
            "060000000000",
            "978000000000",
            "979000000000",
            "3123456",
            "1000003123456",
        ],
    )
    def test_neighbors_of_reserved_ranges_are_valid(self, body: str) -> None:
        raw = body + str(gs1_check_digit(body))
        assert normalize_gtin(raw) == raw.zfill(14)

    def test_barcode_must_be_text(self) -> None:
        with pytest.raises(TypeError, match="barcode string, got int"):
            normalize_gtin(4006381333931)  # type: ignore[arg-type]
