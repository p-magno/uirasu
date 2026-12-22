"""Market-scoped Phase 2 cache (ADR 0021)."""

from dataclasses import dataclass
from typing import Protocol

from uirasu.ports.enricher import Enrichment


@dataclass(frozen=True, slots=True)
class CacheEntry:
    store: str | None
    result: Enrichment


class EnrichmentCache(Protocol):
    def get(self, key: str, now: float) -> CacheEntry | None: ...
    def put(
        self, key: str, now: float, expires: float, store: str | None, result: Enrichment
    ) -> None: ...
