"""Shared storage guarantees for ADR 0021."""

from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.adapters.memory_enrichment import MemoryEnrichment
from uirasu.adapters.sqlite_enrichment import SqliteEnrichment
from uirasu.adapters.sqlite_migrations import bundled_migrations, connect, migrate
from uirasu.ports.enricher import Enrichment, Usage

pytestmark = pytest.mark.contract


@pytest.mark.parametrize("persistent", [True, False])
def test_store(persistent: bool, tmp_path: Path) -> None:
    path = tmp_path / "test.db"
    db = connect(path)
    migrate(db)
    store = SqliteEnrichment(db) if persistent else MemoryEnrichment()
    assert store.get("a", 0) is None
    store.put("a", 10, Enrichment("star", 0.5, "glow", Usage("m", 1, 2)))
    cap = Decimal(".3")
    assert store.adjust("d", cap, cap)
    if persistent:
        db.close()
        db = connect(path)
        store = SqliteEnrichment(db)
    assert store.spent("d") == cap
    assert not store.adjust("d", Decimal(".01"), cap)
    assert store.adjust("d", Decimal("-.1"), cap)
    assert store.spent("d") == Decimal(".2")
    assert store.spent("e") == 0
    assert store.get("a", 9) == Enrichment("star", 0.5, "glow")
    assert store.get("a", 10) is None
    db.close()


def test_v4() -> None:
    db = connect(":memory:")
    assert migrate(db, bundled_migrations()[:4]) == 4
    db.execute("INSERT INTO dedup_admissions VALUES ('orbit','2','BRL','2026-01-01')")
    assert migrate(db) == 5
    assert db.execute("SELECT product_key FROM dedup_admissions").fetchone() == ("orbit",)
    db.close()
