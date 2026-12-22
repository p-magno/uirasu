"""Market-scoped Phase 2 cache (ADR 0021)."""

from typing import Protocol

from uirasu.ports.enricher import Enrichment


class EnrichmentCache(Protocol):
    def get(self, key: str, now: float) -> Enrichment | None: ...
    def put(self, key: str, expires: float, result: Enrichment) -> None: ...
