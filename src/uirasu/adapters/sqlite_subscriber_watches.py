"""SQLite store for Subscriber Watches, separate from the editorial state (ADR 0076, issue #202).

The store lives in its **own** database file, with its own migrations (``watch_migrations/``) and
an application id that marks the file, so it can never be confused with the editorial state file
of ``sqlite_repository`` or with ``watches.toml``: opening either file as a watch store fails.

- **WAL:** a file store runs in write-ahead-log mode, so the engine keeps reading watches while a
  subscriber request is writing, and an interrupted writer is rolled back on the next open.
- **One writer at a time:** each change runs in ``BEGIN IMMEDIATE``; another writer waits up to
  ``busy_timeout`` and then gets ``WatchStoreBusyError`` with nothing changed.
- **Owner scope:** every query filters by ``owner_id``; ids are random and never reused.

Times are stored as UTC ISO 8601 text with microseconds; the price ceiling as exact decimal text
in the market currency; word lists as JSON arrays.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from importlib.resources import files
from pathlib import Path
from typing import Any, TypeVar

from uirasu.adapters.sqlite_migrations import (
    MEMORY,
    Migration,
    MigrationError,
    connect,
    load_migrations,
    migrate,
)
from uirasu.domain.money import Market, Money
from uirasu.domain.subscriber_watch import (
    SubscriberWatch,
    WatchDraft,
    WatchStatus,
    check_owner,
    check_watch_id,
)
from uirasu.domain.watch import WatchCriteria
from uirasu.domain.watch_template import WatchTemplate
from uirasu.ports.subscriber_watches import (
    FamilyLimitError,
    UnknownWatchError,
    WatchRequestReusedError,
    WatchRevisionConflictError,
    WatchStoreBusyError,
    WatchStoreError,
    check_request_id,
)

__all__ = [
    "DEFAULT_BUSY_TIMEOUT",
    "WATCH_STORE_APPLICATION_ID",
    "SqliteSubscriberWatchStore",
    "watch_store_migrations",
]

WATCH_STORE_APPLICATION_ID = 1430868567  # "UIRW"
DEFAULT_BUSY_TIMEOUT = timedelta(seconds=5)
_INSERT_COLUMNS = (
    "id, owner_id, name, market_country, market_currency, market_locale, required_words, "
    "excluded_words, max_price, niches, retailers, status, revision, created_at, updated_at"
)
_COLUMNS = f"{_INSERT_COLUMNS}, message_template"
_T = TypeVar("_T")


def watch_store_migrations() -> tuple[Migration, ...]:
    """The migrations of the watch store, numbered on their own (not the editorial ones)."""
    return load_migrations(files("uirasu.adapters").joinpath("watch_migrations"))


def _time(moment: datetime) -> str:
    if not isinstance(moment, datetime) or moment.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime.")
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def _is_busy(error: sqlite3.OperationalError) -> bool:
    text = str(error).lower()
    return "locked" in text or "busy" in text


def _draft_payload(draft: WatchDraft) -> dict[str, Any]:
    criteria = draft.criteria
    market = criteria.market
    return {
        "name": draft.name,
        "market": [market.country, market.currency, market.locale],
        "required_words": (
            list(criteria.required_words)
            if not draft.variants
            else {"original": criteria.required_words, "variants": draft.variants}
        ),
        "excluded_words": list(criteria.excluded_words),
        "max_price": None if criteria.max_price is None else str(criteria.max_price.amount),
        "niches": sorted(criteria.niches),
        "retailers": sorted(criteria.retailers),
    }


def _fingerprint(operation: str, payload: dict[str, Any]) -> str:
    text = json.dumps({"operation": operation, **payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _row_to_watch(row: tuple[Any, ...]) -> SubscriberWatch:
    try:
        return _decode_watch(row)
    except (ValueError, TypeError, InvalidOperation, OverflowError, RecursionError) as error:
        raise WatchStoreError("invalid stored watch data.") from error


def _stored_strings(raw: str) -> list[str]:
    return _strings(json.loads(raw))


def _strings(values: object) -> list[str]:
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ValueError("expected a stored array of strings.")
    return values


def _decode_watch(row: tuple[Any, ...]) -> SubscriberWatch:
    (
        watch_id,
        owner,
        name,
        country,
        currency,
        locale,
        required,
        excluded,
        max_price,
        niches,
        retailers,
        status,
        revision,
        created_at,
        updated_at,
        template,
    ) = row
    market = Market(country=country, currency=currency, locale=locale)
    words = json.loads(required)
    variants = ()
    if isinstance(words, dict):
        groups = words.get("variants")
        if not isinstance(groups, list):
            raise ValueError("expected a stored array of alternatives")
        variants = tuple(tuple(_strings(group)) for group in groups)
        words = words.get("original")
    criteria = WatchCriteria(
        market=market,
        required_words=tuple(_strings(words)),
        excluded_words=tuple(_stored_strings(excluded)),
        max_price=None if max_price is None else Money(Decimal(max_price), currency),
        niches=frozenset(_stored_strings(niches)),
        retailers=frozenset(_stored_strings(retailers)),
    )
    return SubscriberWatch(
        id=watch_id,
        owner=owner,
        draft=WatchDraft(name=name, criteria=criteria, variants=variants),
        status=WatchStatus(status),
        revision=revision,
        created_at=datetime.fromisoformat(created_at),
        updated_at=datetime.fromisoformat(updated_at),
        template=None if template is None else WatchTemplate(template),
    )


def _check_revision(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("expected_revision must be a positive int.")
    return value


class SqliteSubscriberWatchStore:
    """Owner-scoped Subscriber Watches in a dedicated SQLite file (``SubscriberWatchRepository``).

    One instance owns one connection; open one store per thread or process. Watch ids are random
    (``uuid4``) and never reused.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        busy_timeout: timedelta = DEFAULT_BUSY_TIMEOUT,
    ) -> None:
        if not isinstance(busy_timeout, timedelta) or busy_timeout < timedelta(0):
            raise ValueError("busy_timeout must be a non-negative timedelta.")
        self._connection = connect(path)
        try:
            milliseconds = int(busy_timeout.total_seconds() * 1000)
            self._connection.execute(f"PRAGMA busy_timeout = {milliseconds:d}")
            self._check_file_kind()
            if path != MEMORY:
                self._enable_wal(busy_timeout)
            migrate(self._connection, watch_store_migrations())
        except MigrationError as error:
            self._connection.close()
            cause = error.__cause__
            if isinstance(cause, sqlite3.OperationalError) and _is_busy(cause):
                raise WatchStoreBusyError("the watch store is locked; try again.") from error
            raise
        except sqlite3.OperationalError as error:
            self._connection.close()
            if _is_busy(error):
                raise WatchStoreBusyError("the watch store is locked; try again.") from error
            raise
        except BaseException:
            self._connection.close()
            raise

    def _enable_wal(self, timeout: timedelta) -> None:
        # Concurrent journal mode upgrades can return SQLITE_BUSY without waiting.
        deadline = time.monotonic() + timeout.total_seconds()
        while True:
            try:
                mode = self._connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                break
            except sqlite3.OperationalError as error:
                remaining = deadline - time.monotonic()
                if not _is_busy(error) or remaining <= 0:
                    raise
                time.sleep(min(0.01, remaining))
        if str(mode).lower() != "wal":
            raise MigrationError(f"the watch store needs WAL mode, got {mode!r}.")

    def _check_file_kind(self) -> None:
        # Read both facts from one snapshot even if another opener commits the schema.
        application_id, tables = self._connection.execute(
            "SELECT application_id, EXISTS(SELECT 1 FROM sqlite_master WHERE type = 'table') "
            "FROM pragma_application_id"
        ).fetchone()
        if application_id == WATCH_STORE_APPLICATION_ID:
            return
        if application_id != 0 or tables:
            raise MigrationError(
                "this file is not a subscriber watch store; give the watch store its own file, "
                "separate from the editorial state."
            )

    @property
    def journal_mode(self) -> str:
        return str(self._connection.execute("PRAGMA journal_mode").fetchone()[0]).lower()

    def close(self) -> None:
        self._connection.close()

    # -- transactions -------------------------------------------------------------------------

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        connection = self._connection
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if _is_busy(error):
                raise WatchStoreBusyError("the watch store is locked; try again.") from error
            raise
        try:
            yield connection
            connection.execute("COMMIT")
        except BaseException as error:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            if isinstance(error, sqlite3.OperationalError) and _is_busy(error):
                raise WatchStoreBusyError("the watch store is locked; try again.") from error
            raise

    def _read(self, action: Callable[[sqlite3.Connection], _T]) -> _T:
        try:
            return action(self._connection)
        except sqlite3.OperationalError as error:
            if _is_busy(error):
                raise WatchStoreBusyError("the watch store is locked; try again.") from error
            raise WatchStoreError("the watch store could not be read.") from error
        except sqlite3.DatabaseError as error:
            raise WatchStoreError("the watch store could not be read.") from error

    @staticmethod
    def _owned(connection: sqlite3.Connection, owner: str, watch_id: str) -> SubscriberWatch:
        row = connection.execute(
            f"SELECT {_COLUMNS} FROM subscriber_watches WHERE id = ? AND owner_id = ?",  # noqa: S608 - fixed column list
            (watch_id, owner),
        ).fetchone()
        if row is None:
            raise UnknownWatchError(f"no watch {watch_id} for this owner.")
        return _row_to_watch(row)

    @staticmethod
    def _replayed(
        connection: sqlite3.Connection, owner: str, request_id: str, fingerprint: str
    ) -> SubscriberWatch | None:
        row = connection.execute(
            "SELECT fingerprint, watch_id FROM watch_requests "
            "WHERE owner_id = ? AND request_id = ?",
            (owner, request_id),
        ).fetchone()
        if row is None:
            return None
        if row[0] != fingerprint:
            raise WatchRequestReusedError(
                "this request_id was already used for a different change; use a new one."
            )
        return SqliteSubscriberWatchStore._owned(connection, owner, row[1])

    @staticmethod
    def _remember(
        connection: sqlite3.Connection,
        owner: str,
        request_id: str,
        fingerprint: str,
        watch_id: str,
        now: str,
    ) -> None:
        connection.execute(
            "INSERT INTO watch_requests (owner_id, request_id, fingerprint, watch_id, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (owner, request_id, fingerprint, watch_id, now),
        )

    # -- SubscriberWatchRepository ------------------------------------------------------------

    def create(
        self,
        owner: str,
        draft: WatchDraft,
        *,
        request_id: str,
        now: datetime,
        family_limit: int | None = None,
    ) -> SubscriberWatch:
        check_owner(owner)
        check_request_id(request_id)
        if not isinstance(draft, WatchDraft):
            raise TypeError(f"draft must be a WatchDraft, got {type(draft).__name__}.")
        moment = _time(now)
        payload = _draft_payload(draft)
        fingerprint = _fingerprint("create", payload)
        with self._write() as connection:
            replayed = self._replayed(connection, owner, request_id, fingerprint)
            if replayed is not None:
                return replayed
            if family_limit is not None:
                count = connection.execute(
                    "SELECT COUNT(*) FROM subscriber_watches WHERE owner_id = ?", (owner,)
                ).fetchone()[0]
                if count >= family_limit:
                    raise FamilyLimitError(family_limit)
            watch_id = check_watch_id(uuid.uuid4().hex)
            connection.execute(
                f"INSERT INTO subscriber_watches ({_INSERT_COLUMNS}) "  # noqa: S608 - fixed column list
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    watch_id,
                    owner,
                    payload["name"],
                    *payload["market"],
                    json.dumps(payload["required_words"], ensure_ascii=False),
                    json.dumps(payload["excluded_words"], ensure_ascii=False),
                    payload["max_price"],
                    json.dumps(payload["niches"]),
                    json.dumps(payload["retailers"]),
                    WatchStatus.ACTIVE.value,
                    1,
                    moment,
                    moment,
                ),
            )
            self._remember(connection, owner, request_id, fingerprint, watch_id, moment)
            return self._owned(connection, owner, watch_id)

    def list(self, owner: str) -> tuple[SubscriberWatch, ...]:
        check_owner(owner)
        rows = self._read(
            lambda connection: connection.execute(
                f"SELECT {_COLUMNS} FROM subscriber_watches WHERE owner_id = ? "  # noqa: S608 - fixed column list
                "ORDER BY created_at, id",
                (owner,),
            ).fetchall()
        )
        return tuple(_row_to_watch(row) for row in rows)

    def get(self, owner: str, watch_id: str) -> SubscriberWatch:
        check_owner(owner)
        check_watch_id(watch_id)
        return self._read(lambda connection: self._owned(connection, owner, watch_id))

    def edit(
        self,
        owner: str,
        watch_id: str,
        draft: WatchDraft,
        *,
        expected_revision: int,
        request_id: str,
        now: datetime,
    ) -> SubscriberWatch:
        check_owner(owner)
        check_watch_id(watch_id)
        check_request_id(request_id)
        _check_revision(expected_revision)
        if not isinstance(draft, WatchDraft):
            raise TypeError(f"draft must be a WatchDraft, got {type(draft).__name__}.")
        moment = _time(now)
        payload = _draft_payload(draft)
        fingerprint = _fingerprint(
            "edit", {"watch_id": watch_id, "expected_revision": expected_revision, **payload}
        )
        with self._write() as connection:
            replayed = self._replayed(connection, owner, request_id, fingerprint)
            if replayed is not None:
                return replayed
            current = self._owned(connection, owner, watch_id)
            if current.revision != expected_revision:
                raise WatchRevisionConflictError(watch_id, expected_revision, current.revision)
            connection.execute(
                "UPDATE subscriber_watches SET name = ?, market_country = ?, market_currency = ?, "
                "market_locale = ?, required_words = ?, excluded_words = ?, max_price = ?, "
                "niches = ?, retailers = ?, revision = revision + 1, updated_at = ? "
                "WHERE id = ? AND owner_id = ? AND revision = ?",
                (
                    payload["name"],
                    *payload["market"],
                    json.dumps(payload["required_words"], ensure_ascii=False),
                    json.dumps(payload["excluded_words"], ensure_ascii=False),
                    payload["max_price"],
                    json.dumps(payload["niches"]),
                    json.dumps(payload["retailers"]),
                    moment,
                    watch_id,
                    owner,
                    expected_revision,
                ),
            )
            self._remember(connection, owner, request_id, fingerprint, watch_id, moment)
            return self._owned(connection, owner, watch_id)

    def set_template(
        self,
        owner: str,
        watch_id: str,
        template: WatchTemplate | None,
        *,
        expected_revision: int,
        request_id: str,
        now: datetime,
    ) -> SubscriberWatch:
        """Save the owner's alert text, or restore the default alert line with ``None``."""
        check_owner(owner)
        check_watch_id(watch_id)
        check_request_id(request_id)
        _check_revision(expected_revision)
        if template is not None and not isinstance(template, WatchTemplate):
            raise TypeError(
                f"template must be a WatchTemplate or None, got {type(template).__name__}."
            )
        moment = _time(now)
        text = None if template is None else template.text
        fingerprint = _fingerprint(
            "template",
            {"watch_id": watch_id, "expected_revision": expected_revision, "template": text},
        )
        with self._write() as connection:
            replayed = self._replayed(connection, owner, request_id, fingerprint)
            if replayed is not None:
                return replayed
            current = self._owned(connection, owner, watch_id)
            if current.revision != expected_revision:
                raise WatchRevisionConflictError(watch_id, expected_revision, current.revision)
            connection.execute(
                "UPDATE subscriber_watches SET message_template = ?, revision = revision + 1, "
                "updated_at = ? WHERE id = ? AND owner_id = ? AND revision = ?",
                (text, moment, watch_id, owner, expected_revision),
            )
            self._remember(connection, owner, request_id, fingerprint, watch_id, moment)
            return self._owned(connection, owner, watch_id)

    def _set_status(
        self,
        owner: str,
        watch_id: str,
        status: WatchStatus,
        now: datetime,
        expected_revision: int,
    ) -> SubscriberWatch:
        check_owner(owner)
        check_watch_id(watch_id)
        _check_revision(expected_revision)
        moment = _time(now)
        with self._write() as connection:
            current = self._owned(connection, owner, watch_id)
            if current.status is status:
                return current  # a repeated pause or resume changes nothing
            if current.revision != expected_revision:
                raise WatchRevisionConflictError(watch_id, expected_revision, current.revision)
            connection.execute(
                "UPDATE subscriber_watches SET status = ?, revision = revision + 1, "
                "updated_at = ? WHERE id = ? AND owner_id = ?",
                (status.value, moment, watch_id, owner),
            )
            return self._owned(connection, owner, watch_id)

    def pause(
        self, owner: str, watch_id: str, *, now: datetime, expected_revision: int
    ) -> SubscriberWatch:
        return self._set_status(owner, watch_id, WatchStatus.PAUSED, now, expected_revision)

    def resume(
        self, owner: str, watch_id: str, *, now: datetime, expected_revision: int
    ) -> SubscriberWatch:
        return self._set_status(owner, watch_id, WatchStatus.ACTIVE, now, expected_revision)

    def delete(self, owner: str, watch_id: str, *, expected_revision: int) -> bool:
        check_owner(owner)
        check_watch_id(watch_id)
        _check_revision(expected_revision)
        with self._write() as connection:
            try:
                current = self._owned(connection, owner, watch_id)
            except UnknownWatchError:
                return False
            if current.revision != expected_revision:
                raise WatchRevisionConflictError(watch_id, expected_revision, current.revision)
            connection.execute(
                "DELETE FROM subscriber_watches WHERE id = ? AND owner_id = ?", (watch_id, owner)
            )
            return True

    def active_watches(self) -> tuple[SubscriberWatch, ...]:
        rows = self._read(
            lambda connection: connection.execute(
                f"SELECT {_COLUMNS} FROM subscriber_watches WHERE status = ? "  # noqa: S608 - fixed column list
                "ORDER BY created_at, id",
                (WatchStatus.ACTIVE.value,),
            ).fetchall()
        )
        return tuple(_row_to_watch(row) for row in rows)

    def prune_requests(self, before: datetime) -> int:
        """Forget request ids recorded before ``before``; returns how many were removed."""
        moment = _time(before)
        with self._write() as connection:
            cursor = connection.execute(
                "DELETE FROM watch_requests WHERE created_at < ?", (moment,)
            )
            return cursor.rowcount
