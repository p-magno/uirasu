# 0014. SQLite Migrations with Numbered SQL Files and `PRAGMA user_version`

- **Date:** 2026-12-09
- **Status:** Accepted
- **Decides:** #4

## Context

`v0.2.0` persists `Discovered Product` records and price history in SQLite (ADR 0010). That database lives for months on the owner's PC, so table changes must upgrade it in place without losing data. The prototype collector in the private repository only runs `CREATE TABLE IF NOT EXISTS`, which never changes an existing table.

## Decision

1. Schema changes are ordered, forward-only SQL files (`migrations/0001_initial.sql`, `0002_<change>.sql`, …).
2. A small runner in the standard-library `sqlite3` module reads `PRAGMA user_version`, applies only the missing files in order. Each file and its `PRAGMA user_version` bump run inside one explicit transaction (`BEGIN` … `COMMIT`, with the connection in autocommit mode and without `executescript`, which commits implicitly), so a failure leaves both the schema and the version unchanged.
3. Migrations are tested against in-memory SQLite databases, including upgrading a database created by an earlier version.

**User rationale:** Avoid adding external libraries without need.

## Considered Options

- **SQLAlchemy + Alembic:** Automatic migration generation and an easy path to PostgreSQL, but two large dependencies for three or four tables and a repository layer coupled to the ORM.
- **`yoyo-migrations`:** Ready-made tracking and rollback, but a dependency for what about 40 lines already cover.

## Consequences

- Every schema change is written by hand in SQL, which keeps it readable and reviewable.
- There is no automatic rollback; a mistake is fixed by a new forward migration.
- The SQL files can be adopted by a larger migration tool later.
