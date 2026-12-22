"""Single event loop cache and spend ledger (ADR 0021)."""

from decimal import Decimal

from uirasu.ports.enricher import Enrichment


class MemoryEnrichment:
    def __init__(self) -> None:
        self.entries: dict[str, tuple[float, Enrichment]] = {}
        self.days: dict[str, Decimal] = {}

    def get(self, key: str, now: float) -> Enrichment | None:
        entry = self.entries.get(key)
        return entry[1] if entry and entry[0] > now else None

    def put(self, key: str, expires: float, result: Enrichment) -> None:
        self.entries[key] = (expires, Enrichment(result.niche, result.confidence, result.summary))

    def spent(self, day: str) -> Decimal:
        return self.days.get(day, Decimal(0))

    def adjust(self, day: str, delta: Decimal, cap: Decimal) -> bool:
        total = self.spent(day) + delta
        if not 0 <= total <= cap:
            return False
        self.days[day] = total
        return True
