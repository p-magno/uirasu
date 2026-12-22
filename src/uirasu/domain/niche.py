"""Niche taxonomy and the Stage 1 deterministic rule classifier (ADR 0008).

A **Niche** is a topical vertical assigned to an **Offer**. Its rules (keywords, brands, and
exclusions) come only from ``niches.toml`` (ADR 0025); no niche list is hardcoded here.

Matching works on whole words after diacritics, case, and trademark signs are folded, and each
rule word also matches its simple plural: ``"placa de video"`` matches ``"Placa de Vídeo™ RTX
4070"``, ``"teclado"`` matches ``"Teclados"``, but ``"mouse"`` does not match ``"Mousepad"``. A
niche matches when
one of its keywords or brands appears and none of its exclusions does; an exclusion only cancels
its own niche. When several niches match, the highest ``priority`` wins, and ties go to the niche
declared first. An Offer that matches nothing gets the explicit ``uncategorized`` niche.

A **combo** of two main products of different niches also carries the second niche (ADR 0094). It
is recognized only in the plain form "A e B", "A + B" or "A & B", where each side starts with one of
its niche's ``combo_keywords``. A title that marks a bonus or a compatibility ("com", "para",
"brinde", "grátis", "incluso") or a two-in-one is never a combo.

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
    "fill_uncategorized",
]

UNCATEGORIZED = "uncategorized"
_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_WORD_RE = re.compile(r"[a-z0-9]+")
# Trademark-like signs would otherwise decompose (NFKD) into letters glued to the word:
# "Intel™" would become "inteltm" and miss the rule "intel".
_MARKS = str.maketrans(dict.fromkeys("™®©℠℗", " "))
_PLURAL_ENDINGS = ("", "s", "es")
_JOINER = re.compile(r"\s+(?:\+|&|e)\s+", re.IGNORECASE)
_SHORT_MARKER = re.compile(r"\b[cp]/|\b\d\s*em\s*\d", re.IGNORECASE)  # "c/", "p/", "2 em 1"
_MARKER_WORDS = frozenset(
    [
        "com",
        "para",
        "pra",
        "compativel",
        "brinde",
        "gratis",
        "inclui",
        "incluso",
        "inclusa",
        "incluido",
        "incluida",
        "acompanha",
        "ganhe",
    ]
)


def _words(text: str) -> tuple[str, ...]:
    decomposed = unicodedata.normalize("NFKD", text.translate(_MARKS))
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    return tuple(_WORD_RE.findall(folded))


def _phrase(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, str):
        raise ValueError(f"{what} must contain strings, got {type(value).__name__}.")
    words = _words(value)
    if not words:
        raise ValueError(f"{what} has a phrase with no letters or digits: {value!r}.")
    if len(words) == 1 and len(words[0]) == 1:
        raise ValueError(
            f"{what} has a rule {value!r} that becomes a single character, which would match "
            "too much (for example the C in USB-C)."
        )
    return words


def _phrases(values: Iterable[str], what: str) -> tuple[str, ...]:
    if isinstance(values, str):
        raise ValueError(f"{what} must be a collection of phrases, not one string.")
    return tuple(values)


def _word_matches(title_word: str, rule_word: str) -> bool:
    """A rule word also matches its simple plural (``teclado`` -> ``teclados``)."""
    return title_word in (rule_word + ending for ending in _PLURAL_ENDINGS)


def _contains(words: tuple[str, ...], word_set: frozenset[str], phrase: tuple[str, ...]) -> bool:
    if len(phrase) == 1:
        return any(phrase[0] + ending in word_set for ending in _PLURAL_ENDINGS)
    size = len(phrase)
    return any(
        all(_word_matches(words[i + j], phrase[j]) for j in range(size))
        for i in range(len(words) - size + 1)
    )


@dataclass(frozen=True, slots=True)
class Niche:
    """One Niche and its matching rules."""

    id: str
    name: str
    keywords: tuple[str, ...] = ()
    brands: tuple[str, ...] = ()
    exclusions: tuple[str, ...] = ()
    priority: int = 0
    combo_keywords: tuple[str, ...] = ()
    _combos: tuple[tuple[str, ...], ...] = field(init=False, repr=False, compare=False)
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
        for name in ("keywords", "brands", "exclusions", "combo_keywords"):
            # Materialize once: a generator would be empty the second time it is read.
            object.__setattr__(self, name, _phrases(getattr(self, name), f"{self.id}.{name}"))
        if not self.keywords and not self.brands:
            raise ValueError(f"niche {self.id!r} needs at least one keyword or brand.")
        if not set(self.combo_keywords) <= set(self.keywords):
            raise ValueError(f"{self.id}.combo_keywords must be keywords of the niche.")
        combos = tuple(_phrase(v, f"{self.id}.combo_keywords") for v in self.combo_keywords)
        object.__setattr__(self, "_combos", combos)
        matchers = tuple(
            (value, _phrase(value, f"{self.id}.rules")) for value in (*self.keywords, *self.brands)
        )
        excluders = tuple(_phrase(value, f"{self.id}.exclusions") for value in self.exclusions)
        object.__setattr__(self, "_matchers", matchers)
        object.__setattr__(self, "_excluders", excluders)

    def match(self, words: tuple[str, ...], word_set: frozenset[str] | None = None) -> str | None:
        """The first keyword or brand that matched, or ``None`` (also when an exclusion applies)."""
        present = frozenset(words) if word_set is None else word_set
        matched = next(
            (value for value, phrase in self._matchers if _contains(words, present, phrase)),
            None,
        )
        if matched is None or any(_contains(words, present, p) for p in self._excluders):
            return None
        return matched

    def leading_combo_keyword(self, words: tuple[str, ...]) -> tuple[str, ...] | None:
        """The ``combo_keywords`` phrase the words start with, or ``None``."""
        for phrase in self._combos:
            head = words[: len(phrase)]
            if len(head) == len(phrase) and all(map(_word_matches, head, phrase)):
                return phrase
        return None

    def excludes(self, words: tuple[str, ...]) -> bool:
        present = frozenset(words)
        return any(_contains(words, present, p) for p in self._excluders)

    def without_combo_keywords(self, words: tuple[str, ...]) -> tuple[str, ...]:
        """``words`` without the places that name this niche's main products."""
        for phrase in self._combos:
            size, start = len(phrase), 0
            while start <= len(words) - size:
                if all(map(_word_matches, words[start : start + size], phrase)):
                    words = words[:start] + words[start + size :]
                else:
                    start += 1
        return words


@dataclass(frozen=True, slots=True)
class NicheAssignment:
    """The Niche assigned to an Offer and the rule that decided it.

    ``also`` is the Niche of the second main product of a combo (ADR 0094).
    """

    niche: str
    reason: str
    also: str | None = None

    @property
    def is_uncategorized(self) -> bool:
        return self.niche == UNCATEGORIZED


def fill_uncategorized(
    assigned: NicheAssignment, suggested: str | None, known: frozenset[str]
) -> NicheAssignment:
    """Use the Source's suggested Niche only when no rule decided and it is ``known`` (ADR 0098)."""
    if not assigned.is_uncategorized or suggested not in known:
        return assigned
    return NicheAssignment(suggested, "suggested by the source")


@dataclass(frozen=True, slots=True)
class RuleNicheClassifier:
    """Stage 1 ``NicheClassifier``: deterministic rules from ``niches.toml``."""

    niches: Sequence[Niche]
    _by_priority: tuple[Niche, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        niches = tuple(self.niches)
        if not all(isinstance(n, Niche) for n in niches):
            raise ValueError("niches must contain Niche values.")
        ids = [n.id for n in niches]
        if len(set(ids)) != len(ids):
            raise ValueError("niche ids must be unique.")
        object.__setattr__(self, "niches", niches)
        # Stable sort: equal priorities keep the declared order, so the first match is the winner.
        object.__setattr__(self, "_by_priority", tuple(sorted(niches, key=lambda n: -n.priority)))

    def classify(self, title: str) -> NicheAssignment:
        """Assign the highest-priority matching Niche, or ``uncategorized``."""
        if not isinstance(title, str):
            raise TypeError(f"expected a title string, got {type(title).__name__}.")
        words = _words(title)
        word_set = frozenset(words)
        combo = self._combo(title, words)
        if combo is not None:
            return combo
        for niche in self._by_priority:
            matched = niche.match(words, word_set)
            if matched is not None:
                return NicheAssignment(niche.id, f"matched {matched!r}")
        return NicheAssignment(UNCATEGORIZED, "no niche rule matched")

    def _combo(self, title: str, words: tuple[str, ...]) -> NicheAssignment | None:
        sides = _JOINER.split(title)
        if len(sides) != 2 or _SHORT_MARKER.search(title) or not _MARKER_WORDS.isdisjoint(words):
            return None
        found = []
        for side in sides:
            head = _words(side)
            if head[:1] in (("kit",), ("combo",)):
                head = head[1:]
            found.append(
                next((n for n in self._by_priority if n.leading_combo_keyword(head)), None)
            )
        first, second = found
        if first is None or second is None or first.id == second.id:
            return None
        # A phone excludes "tablet", but not when the tablet is the other product of the combo.
        if first.excludes(second.without_combo_keywords(words)) or second.excludes(
            first.without_combo_keywords(words)
        ):
            return None
        main, other = sorted((first, second), key=self._by_priority.index)
        return NicheAssignment(main.id, f"combo of {main.id!r} and {other.id!r}", also=other.id)
