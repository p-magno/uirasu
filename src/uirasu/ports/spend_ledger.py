"""Atomic daily USD balance including outstanding reservations (ADR 0021)."""

from decimal import Decimal
from typing import Protocol


class SpendLedger(Protocol):
    def spent(self, day: str) -> Decimal: ...
    def adjust(self, day: str, delta: Decimal, cap: Decimal) -> bool: ...
