"""Persist reservations before sending requests (ADRs 0014, 0021)."""

import sqlite3
from dataclasses import dataclass
from decimal import Decimal

from uirasu.ports.enricher import Enrichment
from uirasu.ports.enrichment_cache import CacheEntry


@dataclass(frozen=True, slots=True)
class SqliteEnrichment:
    db: sqlite3.Connection

    def get(self, key: str, now: float) -> CacheEntry | None:
        row = self.db.execute(
            "SELECT store, niche, confidence, summary FROM enrichment_cache "
            "WHERE cache_key=? AND expires>?",
            (key, now),
        ).fetchone()
        return CacheEntry(row[0], Enrichment(*row[1:])) if row else None

    def put(
        self, key: str, now: float, expires: float, store: str | None, result: Enrichment
    ) -> None:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("DELETE FROM enrichment_cache WHERE expires<=?", (now,))
            self.db.execute(
                "INSERT OR REPLACE INTO enrichment_cache VALUES (?,?,?,?,?,?)",
                (key, expires, store, result.niche, result.confidence, result.summary),
            )

    def spent(self, day: str) -> Decimal:
        row = self.db.execute("SELECT usd FROM enrichment_spend WHERE day=?", (day,)).fetchone()
        return Decimal(row[0]) if row else Decimal(0)

    def reserve(self, day: str, delta: Decimal, cap: Decimal) -> bool:
        return self._change(day, delta, cap)

    def settle(self, day: str, delta: Decimal) -> None:
        self._change(day, delta, None)

    def _change(self, day: str, delta: Decimal, cap: Decimal | None) -> bool:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            total = self.spent(day) + delta
            if cap is not None and not 0 <= total <= cap:
                return False
            self.db.execute(
                "INSERT OR REPLACE INTO enrichment_spend VALUES (?,?)", (day, str(total))
            )
        return True
