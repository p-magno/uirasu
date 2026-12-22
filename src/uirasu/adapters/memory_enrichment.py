"""Single event loop cache and spend ledger (ADR 0021)."""

from decimal import Decimal

from uirasu.ports.enricher import Enrichment
from uirasu.ports.enrichment_cache import CacheEntry


class MemoryEnrichment:
    def __init__(self) -> None:
        self.entries: dict[str, tuple[float, CacheEntry]] = {}
        self.days: dict[str, Decimal] = {}

    def get(self, key: str, now: float) -> CacheEntry | None:
        entry = self.entries.get(key)
        return entry[1] if entry and entry[0] > now else None

    def put(
        self, key: str, now: float, expires: float, store: str | None, result: Enrichment
    ) -> None:
        self.entries = {k: v for k, v in self.entries.items() if v[0] > now}
        self.entries[key] = (
            expires,
            CacheEntry(store, Enrichment(result.niche, result.confidence, result.summary)),
        )

    def spent(self, day: str) -> Decimal:
        return self.days.get(day, Decimal(0))

    def reserve(self, day: str, delta: Decimal, cap: Decimal) -> bool:
        total = self.spent(day) + delta
        if not 0 <= total <= cap:
            return False
        self.days[day] = total
        return True

    def settle(self, day: str, delta: Decimal) -> None:
        self.days[day] = self.spent(day) + delta
