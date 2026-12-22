"""Provider-independent Phase 2 output (ADRs 0008, 0020, 0023)."""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from uirasu.domain.offer import Offer


@dataclass(frozen=True, slots=True)
class Usage:
    model: str
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True, slots=True)
class Enrichment:
    niche: str | None = None
    confidence: float | None = None
    summary: str | None = None
    usage: Usage | None = None

    def __post_init__(self) -> None:
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("confidence must be between 0 and 1.")


class EnrichmentError(Exception):
    """The provider could not return usable structured data."""


class ProviderLimitError(EnrichmentError):
    """Pause requests, even if the provider did not give a delay."""

    def __init__(self, retry_after_seconds: float | None = None) -> None:
        super().__init__("Provider rate limit reached.")
        self.retry_after_seconds = retry_after_seconds


@runtime_checkable
class AsyncEnricher(Protocol):
    async def enrich(self, offer: Offer) -> Enrichment: ...
