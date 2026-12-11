"""Niche taxonomy and the Stage 1 deterministic rule classifier (ADR 0008).

A **Niche** is a topical vertical assigned to an **Offer**. Its rules (keywords, brands, and
exclusions) come only from ``niches.toml`` (ADR 0025); no niche list is hardcoded here.

Matching works on whole words after diacritics and case are folded: a rule ``"placa de video"``
matches ``"Placa de Vídeo RTX 4070"`` but ``"ssd"`` does not match ``"SSDs"``. A niche matches when
one of its keywords or brands appears and none of its exclusions does; an exclusion only cancels
its own niche. When several niches match, the highest ``priority`` wins, and ties go to the niche
declared first. An Offer that matches nothing gets the explicit ``uncategorized`` niche.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

__all__ = [
    "UNCATEGORIZED",
    "Niche",
    "NicheAssignment",
    "RuleNicheClassifier",
]

UNCATEGORIZED = "uncategorized"
_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_WORD_RE = re.compile(r"[a-z0-9]+")


def _words(text: str) -> tuple[str, ...]:
    decomposed = unicodedata.normalize("NFKD", text)
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    return tuple(_WORD_RE.findall(folded))


def _phrases(values: Iterable[str], what: str) -> tuple[tuple[str, ...], ...]:
    if isinstance(values, str):
        raise ValueError(f"{what} must be a collection of phrases, not one string.")
    phrases = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError(f"{what} must contain strings, got {type(value).__name__}.")
        words = _words(value)
        if not words:
            raise ValueError(f"{what} has a phrase with no letters or digits: {value!r}.")
        phrases.append(words)
    return tuple(phrases)


def _contains(words: tuple[str, ...], phrase: tuple[str, ...]) -> bool:
    size = len(phrase)
    return any(words[i : i + size] == phrase for i in range(len(words) - size + 1))


@dataclass(frozen=True, slots=True)
class Niche:
    """One Niche and its matching rules."""

    id: str
    name: str
    keywords: tuple[str, ...] = ()
    brands: tuple[str, ...] = ()
    exclusions: tuple[str, ...] = ()
    priority: int = 0
    _matchers: tuple[tuple[str, tuple[str, ...]], ...] = field(
        init=False, repr=False, compare=False
    )
    _excluders: tuple[tuple[str, ...], ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _ID_RE.fullmatch(self.id):
            raise ValueError(f"id must be a lowercase identifier, got {self.id!r}.")
        if self.id == UNCATEGORIZED:
            raise ValueError(f"{UNCATEGORIZED!r} is reserved for offers that match no niche.")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string.")
        if not isinstance(self.priority, int) or isinstance(self.priority, bool):
            raise ValueError("priority must be an int.")
        phrases = {}
        for name in ("keywords", "brands", "exclusions"):
            phrases[name] = _phrases(getattr(self, name), f"{self.id}.{name}")
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not self.keywords and not self.brands:
            raise ValueError(f"niche {self.id!r} needs at least one keyword or brand.")
        values = (*self.keywords, *self.brands)
        object.__setattr__(
            self,
            "_matchers",
            tuple(zip(values, phrases["keywords"] + phrases["brands"], strict=True)),
        )
        object.__setattr__(self, "_excluders", phrases["exclusions"])

    def match(self, words: tuple[str, ...]) -> str | None:
        """The keyword or brand that matched, or ``None`` (also when an exclusion applies)."""
        if any(_contains(words, phrase) for phrase in self._excluders):
            return None
        return next((value for value, phrase in self._matchers if _contains(words, phrase)), None)


@dataclass(frozen=True, slots=True)
class NicheAssignment:
    """The Niche assigned to an Offer and the rule that decided it."""

    niche: str
    reason: str

    @property
    def is_uncategorized(self) -> bool:
        return self.niche == UNCATEGORIZED


@dataclass(frozen=True, slots=True)
class RuleNicheClassifier:
    """Stage 1 ``NicheClassifier``: deterministic rules from ``niches.toml``."""

    niches: Sequence[Niche]

    def __post_init__(self) -> None:
        niches = tuple(self.niches)
        if not all(isinstance(n, Niche) for n in niches):
            raise ValueError("niches must contain Niche values.")
        ids = [n.id for n in niches]
        if len(set(ids)) != len(ids):
            raise ValueError("niche ids must be unique.")
        object.__setattr__(self, "niches", niches)

    def classify(self, title: str) -> NicheAssignment:
        """Assign the highest-priority matching Niche, or ``uncategorized``."""
        if not isinstance(title, str):
            raise TypeError(f"expected a title string, got {type(title).__name__}.")
        words = _words(title)
        best: tuple[Niche, str] | None = None
        for niche in self.niches:
            matched = niche.match(words)
            if matched is not None and (best is None or niche.priority > best[0].priority):
                best = (niche, matched)
        if best is None:
            return NicheAssignment(UNCATEGORIZED, "no niche rule matched")
        niche, matched = best
        return NicheAssignment(niche.id, f"matched {matched!r}")
