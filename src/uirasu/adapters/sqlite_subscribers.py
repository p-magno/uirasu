"""The pilot's subscriber registry in the watch store's SQLite file (ADR 0086, ADR 0087).

Same file and connection as the Subscriber Watches, so one database is backed up and a
subscriber's watches and registry row move together. ``owner_id`` is a random id of our own
(``s-`` and 16 hex digits); the Telegram user id is kept only in this table (ADR 0087, D3).
"""

from __future__ import annotations

import secrets
import sqlite3
from collections.abc import Callable
from datetime import datetime

from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore, _time
from uirasu.domain.subscriber_watch import check_owner
from uirasu.ports.subscribers import Subscriber, check_telegram_id

__all__ = ["SqliteSubscriberRegistry", "new_owner_id"]

_COLUMNS = "owner_id, telegram_id, joined_at, stopped_at, blocked_at, unblocked_at"


def new_owner_id() -> str:
    """A random owner id that says nothing about the person."""
    return "s-" + secrets.token_hex(8)


def _when(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _row(
    row: tuple[str, int, str, str | None, str | None, str | None] | None,
) -> Subscriber | None:
    if row is None:
        return None
    owner, telegram_id, joined, stopped, blocked, unblocked = row
    return Subscriber(
        owner,
        telegram_id,
        datetime.fromisoformat(joined),
        _when(stopped),
        _when(blocked),
        _when(unblocked),
    )


class SqliteSubscriberRegistry:
    """``SubscriberRegistry`` over a ``SqliteSubscriberWatchStore`` (shares its connection)."""

    def __init__(
        self, store: SqliteSubscriberWatchStore, *, owner_factory: Callable[[], str] = new_owner_id
    ) -> None:
        self._store = store
        self._owner_factory = owner_factory

    def __repr__(self) -> str:
        return "SqliteSubscriberRegistry()"

    @staticmethod
    def _select(connection: sqlite3.Connection, where: str, value: object) -> Subscriber | None:
        query = f"SELECT {_COLUMNS} FROM subscribers WHERE {where} = ?"  # noqa: S608 - fixed names
        return _row(connection.execute(query, (value,)).fetchone())

    def find(self, telegram_id: int) -> Subscriber | None:
        check_telegram_id(telegram_id)
        return self._store._read(lambda c: self._select(c, "telegram_id", telegram_id))

    def get(self, owner: str) -> Subscriber | None:
        check_owner(owner)
        return self._store._read(lambda c: self._select(c, "owner_id", owner))

    def join(self, telegram_id: int, *, now: datetime) -> Subscriber:
        check_telegram_id(telegram_id)
        joined = _time(now)
        with self._store._write() as connection:
            found = self._select(connection, "telegram_id", telegram_id)
            if found is None:
                owner = check_owner(self._owner_factory())
                connection.execute(
                    f"INSERT INTO subscribers ({_COLUMNS}) VALUES (?, ?, ?, NULL, NULL, NULL)",  # noqa: S608
                    (owner, telegram_id, joined),
                )
            elif found.active:
                return found  # a replayed /start changes nothing
            else:
                owner = found.owner
                connection.execute(
                    "UPDATE subscribers SET stopped_at = NULL, blocked_at = NULL, "
                    "unblocked_at = ? WHERE owner_id = ?",
                    (joined, owner),
                )
            return self._known(connection, owner)

    def _known(self, connection: sqlite3.Connection, owner: str) -> Subscriber:
        found = self._select(connection, "owner_id", owner)
        if found is None:
            raise LookupError("unknown subscriber")
        return found

    def _set(self, owner: str, column: str, value: str | None, *, keep_first: bool) -> Subscriber:
        check_owner(owner)
        keep = f" AND {column} IS NULL" if keep_first else ""
        with self._store._write() as connection:
            self._known(connection, owner)
            connection.execute(
                f"UPDATE subscribers SET {column} = ? WHERE owner_id = ?{keep}",  # noqa: S608
                (value, owner),
            )
            return self._known(connection, owner)

    def stop(self, owner: str, *, now: datetime) -> Subscriber:
        return self._set(owner, "stopped_at", _time(now), keep_first=True)

    def mark_blocked(self, owner: str, *, now: datetime) -> Subscriber:
        check_owner(owner)
        with self._store._write() as connection:
            found = self._known(connection, owner)
            if found.unblocked_at is not None and now < found.unblocked_at:
                return found  # a late report from before the person came back
            if found.blocked_at is None:
                connection.execute(
                    "UPDATE subscribers SET blocked_at = ? WHERE owner_id = ?",
                    (_time(now), owner),
                )
            return self._known(connection, owner)

    def unblock(self, owner: str, *, now: datetime) -> Subscriber:
        check_owner(owner)
        with self._store._write() as connection:
            self._known(connection, owner)
            connection.execute(
                "UPDATE subscribers SET blocked_at = NULL, unblocked_at = ? WHERE owner_id = ?",
                (_time(now), owner),
            )
            return self._known(connection, owner)
