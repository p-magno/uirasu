"""Source provenance for the private dashboard (ADR 0044).

Each Product Key counts once per source, including prices excluded from baselines.
Simultaneous leaders share first credit and both show later repeats. Only a sole
leader supplies an upstream vote. Timing suggests an origin, never proves copying.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from uirasu.domain.product_key import ProductKey


class ProvenanceHistory(Protocol):
    """Read only the earliest sighting per Product Key and source."""

    def first_sightings(self) -> dict[ProductKey, dict[str, datetime]]: ...


@dataclass(frozen=True, slots=True)
class Repeat:
    source: str
    delay_seconds: float


@dataclass(frozen=True, slots=True)
class SourceProvenance:
    source: str
    products: int
    first_posts: int
    first_rate: float
    repeats: tuple[Repeat, ...]
    inferred_upstream: str | None


def _upstream(votes: Counter[str]) -> str | None:
    top = votes.most_common(2)
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return None
    return top[0][0]


def source_provenance(history: ProvenanceHistory) -> tuple[SourceProvenance, ...]:
    """Return rows by source, with outgoing repeats sorted by source and delay."""
    products: Counter[str] = Counter()
    first: Counter[str] = Counter()
    repeats: dict[str, list[Repeat]] = defaultdict(list)
    votes: dict[str, Counter[str]] = defaultdict(Counter)
    for sightings in history.first_sightings().values():
        products.update(sightings.keys())
        start = min(sightings.values())
        leaders = [name for name, time in sightings.items() if time == start]
        first.update(leaders)
        for name, time in sightings.items():
            if time == start:
                continue
            repeat = Repeat(name, (time - start).total_seconds())
            for leader in leaders:
                repeats[leader].append(repeat)
            if len(leaders) == 1:
                votes[name][leaders[0]] += 1

    return tuple(
        SourceProvenance(
            name,
            count,
            first[name],
            first[name] / count,
            tuple(sorted(repeats[name], key=lambda r: (r.source, r.delay_seconds))),
            _upstream(votes[name]),
        )
        for name, count in sorted(products.items())
    )
