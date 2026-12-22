"""Forward-only SQLite migrations with ``PRAGMA user_version`` (ADR 0014).

Migrations are the ordered files ``migrations/NNNN_<name>.sql`` in this package. ``migrate``
reads ``PRAGMA user_version`` and applies only the missing files, in order. Each file and its
version bump run inside one explicit transaction (``BEGIN`` … ``COMMIT``, with the connection in
autocommit mode and without ``executescript``, which would commit implicitly), so a failing
migration leaves both the schema and the version unchanged.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from urllib.request import pathname2url

__all__ = [
    "MEMORY",
    "Migration",
    "MigrationError",
    "bundled_migrations",
    "connect",
    "connect_readonly",
    "load_migrations",
    "migrate",
]

_NAME = re.compile(r"(\d{4})_[a-z0-9_]+\.sql")


class MigrationError(RuntimeError):
    """The migrations are inconsistent, or one of them failed (nothing of it was kept)."""


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    sql: str


def bundled_migrations() -> tuple[Migration, ...]:
    """The migrations shipped with the package, checked to be numbered 1, 2, 3, … without gaps."""
    return load_migrations(files("uirasu.adapters").joinpath("migrations"))


def load_migrations(directory: Traversable) -> tuple[Migration, ...]:
    """The ``NNNN_<name>.sql`` files of ``directory``; any other file is ignored."""
    found = []
    for entry in directory.iterdir():
        match = _NAME.fullmatch(entry.name)
        if match:
            found.append(Migration(int(match.group(1)), entry.name, entry.read_text("utf-8")))
    return check_sequence(found)


def check_sequence(migrations: Iterable[Migration]) -> tuple[Migration, ...]:
    ordered = tuple(sorted(migrations, key=lambda m: m.version))
    expected = tuple(range(1, len(ordered) + 1))
    if tuple(m.version for m in ordered) != expected:
        raise MigrationError(
            f"migrations must be numbered {expected}, got {[m.name for m in ordered]}."
        )
    return ordered


def _statements(sql: str) -> list[str]:
    """Split a migration into statements without ``executescript`` (which commits implicitly)."""
    statements, current = [], ""
    for line in sql.splitlines(keepends=True):
        if not current and (not line.strip() or line.lstrip().startswith("--")):
            continue
        current += line
        if sqlite3.complete_statement(current):
            statements.append(current.strip())
            current = ""
    if current.strip():
        raise MigrationError(f"incomplete SQL statement at the end: {current.strip()[:60]!r}")
    return statements


MEMORY = ":memory:"


def connect(path: str | Path) -> sqlite3.Connection:
    """A connection in autocommit mode with foreign keys on (``MEMORY`` for tests).

    A file path is resolved and opened as an escaped ``file:`` URI in read-write-create mode, so
    characters in the name can never add connection options.
    """
    if path == MEMORY:
        connection = sqlite3.connect(MEMORY, isolation_level=None)
    else:
        database = Path(path).expanduser().resolve()
        if database.is_dir():
            raise MigrationError(f"{database} is a folder, not a database file.")
        if not database.parent.is_dir():
            raise MigrationError(f"the folder {database.parent} does not exist.")
        uri = f"file:{pathname2url(str(database))}?mode=rwc"
        connection = sqlite3.connect(uri, uri=True, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def migrate(connection: sqlite3.Connection, migrations: Sequence[Migration] | None = None) -> int:
    """Apply the missing migrations in order and return the resulting schema version."""
    ordered = check_sequence(bundled_migrations() if migrations is None else migrations)
    if connection.isolation_level is not None:
        raise MigrationError("the connection must be in autocommit mode (isolation_level=None).")
    current = connection.execute("PRAGMA user_version").fetchone()[0]
    if current > len(ordered):
        raise MigrationError(
            f"the database is at version {current}, newer than this code ({len(ordered)})."
        )
    for migration in ordered[current:]:
        statements = _statements(migration.sql)  # parsed before BEGIN: a bad file opens nothing
        connection.execute("BEGIN IMMEDIATE")
        try:
            # Another opener may have committed this migration while we waited.
            locked_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if locked_version > len(ordered):
                raise MigrationError("the database was upgraded beyond this code.")
            if locked_version < migration.version:
                for statement in statements:
                    connection.execute(statement)
                connection.execute(f"PRAGMA user_version = {migration.version:d}")
            connection.execute("COMMIT")
        except BaseException as error:
            connection.execute("ROLLBACK")
            if isinstance(error, sqlite3.Error):
                raise MigrationError(f"{migration.name} failed: {error}") from error
            raise
    return connection.execute("PRAGMA user_version").fetchone()[0]


def connect_readonly(path: str | Path) -> sqlite3.Connection:
    """Open an existing current schema without running migrations (ADRs 0014, 0022).

    The assistant offloads reads to a thread. Only share this connection for reads.
    """
    uri = Path(path).expanduser().resolve().as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, isolation_level=None, check_same_thread=False)
    try:
        db.execute("PRAGMA query_only=ON")
        actual = db.execute("PRAGMA user_version").fetchone()[0]
        expected = len(bundled_migrations())
        if actual != expected:
            raise MigrationError(f"Expected schema version {expected}, found {actual}.")
        return db
    except BaseException:
        db.close()
        raise
