"""Persist reservations before sending requests (ADRs 0014, 0021)."""

import sqlite3
from dataclasses import dataclass
from decimal import Decimal

from uirasu.ports.enricher import Enrichment


@dataclass(frozen=True, slots=True)
class SqliteEnrichment:
    db: sqlite3.Connection

    def get(self, key: str, now: float) -> Enrichment | None:
        row = self.db.execute(
            "SELECT niche, confidence, summary FROM enrichment_cache "
            "WHERE cache_key=? AND expires>?",
            (key, now),
        ).fetchone()
        return Enrichment(*row) if row else None

    def put(self, key: str, expires: float, result: Enrichment) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO enrichment_cache VALUES (?,?,?,?,?)",
            (key, expires, result.niche, result.confidence, result.summary),
        )

    def spent(self, day: str) -> Decimal:
        row = self.db.execute("SELECT usd FROM enrichment_spend WHERE day=?", (day,)).fetchone()
        return Decimal(row[0]) if row else Decimal(0)

    def adjust(self, day: str, delta: Decimal, cap: Decimal) -> bool:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            total = self.spent(day) + delta
            if not 0 <= total <= cap:
                return False
            self.db.execute(
                "INSERT OR REPLACE INTO enrichment_spend VALUES (?,?)", (day, str(total))
            )
        return True
