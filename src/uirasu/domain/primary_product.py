"""Offline primary-product experiment (ADR 0089)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from uirasu.domain.niche import NicheAssignment, RuleNicheClassifier, _words

_CONTEXT = re.compile(r"\b(?:para|com|compatível|compativel|inclui|brinde)\b", re.IGNORECASE)
# "Mouse incluso com notebook": up to three words marked as a bonus, then the product that is
# bought. Free shipping ("frete grátis") is not a bonus item.
_LEADING_BONUS = re.compile(
    r"^\s*(?:(?!(?:com|para|frete)\b)\S+\s+){1,3}?"
    r"(?:inclus[oa]|(?:de\s+)?brinde|gr[aá]tis)\s+"
    r"(?:com|na\s+compra\s+d(?:e|o|a))\s+",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Assessment:
    assignment: NicheAssignment
    ambiguous: bool


def assess(title: str, rules: RuleNicheClassifier) -> Assessment:
    """Rank a product keyword above a brand. Abstain on ties and weak evidence."""
    head = _CONTEXT.split(_LEADING_BONUS.sub("", title), maxsplit=1)[0]
    words = _words(head)
    present = frozenset(words)
    scores = {}
    for niche in rules.niches:
        match = niche.match(words, present)
        if match is not None:
            scores[niche.id] = (2 if match in niche.keywords else 1, match)
    winners = [key for key, (score, _) in scores.items() if score == 2]
    if len(winners) == 1:
        winner = winners[0]
        reason = f"primary keyword {scores[winner][1]!r} (2 points)"
        return Assessment(NicheAssignment(winner, reason), ambiguous=False)
    baseline = rules.classify(title)
    cause = "tied keywords" if winners else "no primary keyword"
    reason = f"{cause}, fallback: {baseline.reason}"
    return Assessment(NicheAssignment(baseline.niche, reason), ambiguous=True)
