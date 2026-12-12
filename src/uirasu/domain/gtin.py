"""GS1 barcodes (GTIN) as cross-store product identities (ADR 0007).

Official retail APIs often return a product's barcode: EAN-13 in most of the world, UPC-A (GTIN-12)
in North America, EAN-8 on small packs, and GTIN-14 on cases and logistic units. The same physical
product carries the same GTIN in every store, so a valid one unifies Offers across retailers.

``normalize_gtin`` returns the 14-digit form (GS1 pads shorter GTINs with leading zeros, so an
EAN-13 and its GTIN-14 spelling are one identity), or ``None`` when the barcode cannot identify a
product across stores:

- wrong length (only 8, 12, 13, or 14 digits), non-digits, or a wrong GS1 check digit;
- numbers GS1 reserves for use inside one company or region and for coupons and receipts
  (EAN-13 prefixes ``02``, ``04``, ``05``, ``2``, ``980``-``984``, ``99``; EAN-8 prefixes ``0`` and
  ``2``), which two stores may reuse for different things. The rule reads the base number, so a
  GTIN-14 built on a reserved number (``1`` + ``00000`` + a reserved EAN-8) is refused too, and the
  all-zero number falls in the reserved EAN-8 range;
- ISSN prefix ``977``: every issue of a magazine shares one EAN-13 (the issue number is a separate
  add-on), so it would merge different issues;
- GTIN-14 indicator ``9`` (variable-measure items, priced by weight).

Spaces and hyphens between digits are ignored. Pure and zero-I/O; standard library only.
"""

from __future__ import annotations

__all__ = ["gs1_check_digit", "normalize_gtin"]

_LENGTHS = frozenset({8, 12, 13, 14})
_SEPARATORS = str.maketrans("", "", " -")
_GTIN8_IN_GTIN13 = "00000"
_RESTRICTED_GTIN8 = ("0", "2")
_RESTRICTED_GTIN13 = ("02", "04", "05", "2", "977", "980", "981", "982", "983", "984", "99")
_VARIABLE_MEASURE = "9"


def gs1_check_digit(body: str) -> int:
    """The GS1 check digit for ``body`` (every digit of the GTIN but the last).

    Weights alternate 3 and 1 starting from the rightmost digit of ``body``.
    """
    if not (isinstance(body, str) and body.isascii() and body.isdigit()):
        raise ValueError(f"body must be a string of ASCII digits, got {body!r}.")
    total = sum(int(digit) * (3 if i % 2 == 0 else 1) for i, digit in enumerate(reversed(body)))
    return (10 - total % 10) % 10


def normalize_gtin(raw: str) -> str | None:
    """The 14-digit GTIN for a valid, globally unique barcode, or ``None``."""
    if not isinstance(raw, str):
        raise TypeError(f"expected a barcode string, got {type(raw).__name__}.")
    digits = raw.strip().translate(_SEPARATORS)
    if not (digits.isascii() and digits.isdigit()) or len(digits) not in _LENGTHS:
        return None
    if gs1_check_digit(digits[:-1]) != int(digits[-1]):
        return None
    gtin14 = digits.zfill(14)
    if gtin14.startswith(_VARIABLE_MEASURE):
        return None
    base = gtin14[1:]  # the GTIN-13 without the GTIN-14 indicator digit
    if base.startswith(_GTIN8_IN_GTIN13):
        restricted = base[len(_GTIN8_IN_GTIN13) :].startswith(_RESTRICTED_GTIN8)
    else:
        restricted = base.startswith(_RESTRICTED_GTIN13)
    return None if restricted else gtin14
