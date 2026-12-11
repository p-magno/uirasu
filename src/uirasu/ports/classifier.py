"""NicheClassifier port (ADR 0008; takes the Offer title, ADR 0027).

Stage 1 is the deterministic TOML rule classifier (``uirasu.domain.niche.RuleNicheClassifier``)
and Stage 2 (a trained text model, ADR 0019) implements the same protocol, so the pipeline never
depends on which one is plugged in. The LLM of Stage 3 does not use this port: it runs outside the
critical path through the asynchronous ``AsyncEnricher`` (ADR 0020).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from uirasu.domain.niche import NicheAssignment

__all__ = ["NicheClassifier"]


@runtime_checkable
class NicheClassifier(Protocol):
    """Assigns a Niche to an Offer from its title."""

    def classify(self, title: str) -> NicheAssignment:
        """Return the assigned Niche (``uncategorized`` when nothing matches)."""
        ...
