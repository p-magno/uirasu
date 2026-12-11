"""NicheClassifier port (ADR 0008).

Stage 1 is the deterministic TOML rule classifier (``uirasu.domain.niche.RuleNicheClassifier``);
Stage 2 (a trained model, ADR 0019) and Stage 3 (an LLM, outside the critical path) implement the
same protocol, so the pipeline never depends on which one is plugged in.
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
