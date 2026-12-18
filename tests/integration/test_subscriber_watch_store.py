"""Integration tests for the SQLite Subscriber Watch store (ADR 0076, issue #202).

Every test uses a real database file in ``tmp_path`` (WAL needs a file) and synthetic owners.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from uirasu.adapters.sqlite_migrations import MigrationError, connect, migrate
from uirasu.adapters.sqlite_subscriber_watches import (
    WATCH_STORE_APPLICATION_ID,
    SqliteSubscriberWatchStore,
    watch_store_migrations,
)
from uirasu.app.subscriber_watches import SubscriberWatches, SubscriberWatchMatcher
from uirasu.config.loader import load_config
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import Offer, OfferNormalizer, RawOffer
from uirasu.domain.subscriber_watch import WatchDraft, WatchStatus, WatchTargetError
from uirasu.ports.subscriber_watches import (
    SubscriberWatchRepository,
    UnknownWatchError,
    WatchRequestReusedError,
    WatchRevisionConflictError,
    WatchStoreBusyError,
)

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
A = "owner-a"
B = "owner-b"


def _draft(name: str = "Sneaker", words: tuple[str, ...] = ("nike", "air force")) -> WatchDraft:
    return WatchDraft.from_fields(
        {"name": name, "required_words": list(words), "max_price": "450.00"}, MARKET_BR
    )


def _offer(title: str, price: str = "369,00") -> Offer:
    raw = RawOffer(
        title=title,
        price=price,
        source="example",
        observed_at=T0,
        url="https://www.amazon.com.br/dp/B0EXAMPLE1",
        store="amazon",
    )
    return OfferNormalizer(MARKET_BR).normalize(raw)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "watches.sqlite3"


@pytest.fixture
def store(db: Path):
    opened = SqliteSubscriberWatchStore(db)
    yield opened
    opened.close()


class TestOpening:
    def test_file_store_runs_in_wal_mode_with_its_own_schema(self, store, db: Path) -> None:
        assert store.journal_mode == "wal"
        raw = sqlite3.connect(db)
        try:
            assert raw.execute("PRAGMA application_id").fetchone()[0] == (
                WATCH_STORE_APPLICATION_ID
            )
            assert raw.execute("PRAGMA user_version").fetchone()[0] == len(watch_store_migrations())
        finally:
            raw.close()

    def test_is_a_subscriber_watch_repository(self, store) -> None:
        assert isinstance(store, SubscriberWatchRepository)

    def test_refuses_the_editorial_state_file(self, tmp_path: Path) -> None:
        editorial = tmp_path / "state.sqlite3"
        connection = connect(editorial)
        migrate(connection)
        connection.close()
        with pytest.raises(MigrationError, match="not a subscriber watch store"):
            SqliteSubscriberWatchStore(editorial)

    def test_refuses_any_other_database(self, tmp_path: Path) -> None:
        other = tmp_path / "other.sqlite3"
        connection = sqlite3.connect(other)
        connection.execute("CREATE TABLE anything (x)")
        connection.close()
        with pytest.raises(MigrationError, match="not a subscriber watch store"):
            SqliteSubscriberWatchStore(other)

    def test_refuses_a_foreign_application_id(self, tmp_path: Path) -> None:
        other = tmp_path / "other.sqlite3"
        connection = sqlite3.connect(other)
        connection.execute("PRAGMA application_id = 7")
        connection.close()
        with pytest.raises(MigrationError, match="not a subscriber watch store"):
            SqliteSubscriberWatchStore(other)

    def test_watches_toml_cannot_be_opened_as_a_store(self, tmp_path: Path) -> None:
        toml = tmp_path / "watches.toml"
        toml.write_text('[[watches]]\nid = "x"\n', encoding="utf-8")
        with pytest.raises(sqlite3.DatabaseError):
            SqliteSubscriberWatchStore(toml)

    def test_rejects_a_negative_busy_timeout(self, db: Path) -> None:
        with pytest.raises(ValueError, match="busy_timeout"):
            SqliteSubscriberWatchStore(db, busy_timeout=timedelta(seconds=-1))

    def test_memory_store_for_tests(self) -> None:
        memory = SqliteSubscriberWatchStore(":memory:")
        try:
            assert memory.create(A, _draft(), request_id="r1", now=T0).owner == A
        finally:
            memory.close()


class TestOwnerScopedOperations:
    def test_full_lifecycle(self, store) -> None:
        created = store.create(A, _draft(), request_id="r1", now=T0)
        assert (created.revision, created.status) == (1, WatchStatus.ACTIVE)
        assert created.created_at == created.updated_at == T0
        assert store.get(A, created.id) == created
        assert store.list(A) == (created,)

        edited = store.edit(
            A,
            created.id,
            _draft("Sneaker white", ("nike", "air force", "branco")),
            expected_revision=1,
            request_id="r2",
            now=T0 + timedelta(minutes=1),
        )
        assert edited.revision == 2
        assert edited.draft.name == "Sneaker white"
        assert edited.draft.criteria.required_words == ("nike", "air force", "branco")
        assert edited.created_at == T0
        assert edited.updated_at == T0 + timedelta(minutes=1)

        paused = store.pause(A, created.id, now=T0, expected_revision=2)
        assert (paused.status, paused.revision) == (WatchStatus.PAUSED, 3)
        assert store.active_watches() == ()
        resumed = store.resume(A, created.id, now=T0, expected_revision=3)
        assert (resumed.status, resumed.revision) == (WatchStatus.ACTIVE, 4)
        assert store.active_watches() == (resumed,)

        assert store.delete(A, created.id, expected_revision=4) is True
        assert store.list(A) == ()
        with pytest.raises(UnknownWatchError):
            store.get(A, created.id)

    def test_round_trips_every_criteria_field(self, store) -> None:
        draft = WatchDraft.from_fields(
            {
                "name": "Tênis branco",
                "required_words": ["tênis", "air force"],
                "excluded_words": ["infantil", "meia"],
                "max_price": "450.10",
                "niches": ["fashion", "sports"],
                "retailers": ["amazon", "netshoes"],
            },
            MARKET_BR,
        )
        created = store.create(A, draft, request_id="r1", now=T0)
        assert store.get(A, created.id).draft == draft

    def test_list_is_in_creation_order(self, store) -> None:
        ids = [
            store.create(A, _draft(f"w{i}"), request_id=f"r{i}", now=T0 + timedelta(seconds=i)).id
            for i in range(3)
        ]
        assert [w.id for w in store.list(A)] == ids

    def test_ids_are_random_and_never_reused(self, store) -> None:
        first = store.create(A, _draft(), request_id="r1", now=T0)
        store.delete(A, first.id, expected_revision=1)
        second = store.create(A, _draft(), request_id="r2", now=T0)
        assert first.id != second.id
        assert len(first.id) == 32

    def test_invalid_arguments_are_refused_before_touching_the_store(self, store) -> None:
        with pytest.raises(ValueError, match="owner"):
            store.create("Owner A", _draft(), request_id="r1", now=T0)
        with pytest.raises(ValueError, match="request_id"):
            store.create(A, _draft(), request_id="has space", now=T0)
        with pytest.raises(ValueError, match="request_id"):
            store.create(A, _draft(), request_id="", now=T0)
        with pytest.raises(ValueError, match="request_id"):
            store.create(A, _draft(), request_id="x" * 129, now=T0)
        with pytest.raises(ValueError, match="timezone-aware"):
            store.create(A, _draft(), request_id="r1", now=datetime(2026, 12, 17))
        with pytest.raises(TypeError, match="WatchDraft"):
            store.create(A, {"name": "x"}, request_id="r1", now=T0)
        created = store.create(A, _draft(), request_id="r1", now=T0)
        with pytest.raises(ValueError, match="expected_revision"):
            store.edit(A, created.id, _draft(), expected_revision=0, request_id="r2", now=T0)
        with pytest.raises(ValueError, match="expected_revision"):
            store.pause(A, created.id, now=T0, expected_revision=True)
        with pytest.raises(ValueError, match="expected_revision"):
            store.delete(A, created.id, expected_revision=-1)
        with pytest.raises(TypeError, match="WatchDraft"):
            store.edit(A, created.id, "x", expected_revision=1, request_id="r3", now=T0)
        assert store.list(A) == (created,)


class TestCrossAccountIsolation:
    def test_another_owner_sees_nothing_and_changes_nothing(self, store) -> None:
        mine = store.create(A, _draft(), request_id="same-id", now=T0)
        theirs = store.create(B, _draft(), request_id="same-id", now=T0)
        assert mine.id != theirs.id  # one request id per owner, not global
        assert store.list(B) == (theirs,)
        for action in (
            lambda: store.get(B, mine.id),
            lambda: store.edit(
                B, mine.id, _draft("x"), expected_revision=1, request_id="e", now=T0
            ),
            lambda: store.pause(B, mine.id, now=T0, expected_revision=1),
            lambda: store.resume(B, mine.id, now=T0, expected_revision=1),
        ):
            with pytest.raises(UnknownWatchError):
                action()
        assert store.delete(B, mine.id, expected_revision=1) is False
        assert store.get(A, mine.id) == mine

    def test_unknown_and_foreign_ids_raise_the_same_error(self, store) -> None:
        mine = store.create(A, _draft(), request_id="r1", now=T0)
        with pytest.raises(UnknownWatchError) as foreign:
            store.get(B, mine.id)
        with pytest.raises(UnknownWatchError) as missing:
            store.get(B, "0" * 32)
        assert str(foreign.value).replace(mine.id, "?") == str(missing.value).replace("0" * 32, "?")

    def test_a_request_id_of_another_owner_does_not_replay_their_watch(self, store) -> None:
        store.create(A, _draft("mine"), request_id="r1", now=T0)
        theirs = store.create(B, _draft("mine"), request_id="r1", now=T0)
        assert theirs.owner == B
        assert len(store.list(A)) == len(store.list(B)) == 1

    def test_service_refuses_targets_and_keeps_owner_scope(self, store) -> None:
        service = SubscriberWatches(store, MARKET_BR, clock=lambda: T0)
        with pytest.raises(WatchTargetError):
            service.create(
                A,
                {"name": "x", "required_words": ["nike"], "destinations": ["editorial-general"]},
                request_id="r1",
            )
        with pytest.raises(WatchTargetError):
            service.create(
                A, {"name": "x", "required_words": ["nike"], "owner": B}, request_id="r1"
            )
        assert store.list(A) == store.list(B) == ()


class TestDuplicateRequests:
    def test_a_repeated_create_returns_the_first_watch(self, store) -> None:
        first = store.create(A, _draft(), request_id="r1", now=T0)
        again = store.create(A, _draft(), request_id="r1", now=T0 + timedelta(seconds=5))
        assert again == first
        assert len(store.list(A)) == 1

    def test_a_request_id_reused_for_other_content_is_refused(self, store) -> None:
        store.create(A, _draft("one"), request_id="r1", now=T0)
        with pytest.raises(WatchRequestReusedError):
            store.create(A, _draft("two"), request_id="r1", now=T0)
        assert len(store.list(A)) == 1

    def test_a_repeated_edit_is_applied_once(self, store) -> None:
        created = store.create(A, _draft(), request_id="r1", now=T0)
        edited = store.edit(
            A, created.id, _draft("new"), expected_revision=1, request_id="r2", now=T0
        )
        again = store.edit(
            A, created.id, _draft("new"), expected_revision=1, request_id="r2", now=T0
        )
        assert again == edited
        assert again.revision == 2

    def test_an_edit_request_id_cannot_replay_as_a_create(self, store) -> None:
        created = store.create(A, _draft(), request_id="r1", now=T0)
        store.edit(A, created.id, _draft(), expected_revision=1, request_id="r2", now=T0)
        with pytest.raises(WatchRequestReusedError):
            store.create(A, _draft(), request_id="r2", now=T0)

    def test_replaying_a_create_after_delete_does_not_bring_it_back(self, store) -> None:
        created = store.create(A, _draft(), request_id="r1", now=T0)
        assert store.delete(A, created.id, expected_revision=1) is True
        with pytest.raises(UnknownWatchError):
            store.create(A, _draft(), request_id="r1", now=T0)
        assert store.list(A) == ()

    def test_repeated_pause_resume_and_delete_are_harmless(self, store) -> None:
        created = store.create(A, _draft(), request_id="r1", now=T0)
        paused = store.pause(A, created.id, now=T0, expected_revision=1)
        # a duplicate tap carries the revision it was shown: still a no-op, not a conflict
        assert store.pause(A, created.id, now=T0, expected_revision=1) == paused
        resumed = store.resume(A, created.id, now=T0, expected_revision=2)
        assert store.resume(A, created.id, now=T0, expected_revision=2) == resumed
        with pytest.raises(WatchRevisionConflictError):
            store.pause(A, created.id, now=T0, expected_revision=1)
        assert store.get(A, created.id) == resumed
        assert store.delete(A, created.id, expected_revision=3) is True
        assert store.delete(A, created.id, expected_revision=3) is False

    def test_prune_requests_forgets_old_request_ids(self, store) -> None:
        store.create(A, _draft(), request_id="old", now=T0)
        store.create(A, _draft("b"), request_id="new", now=T0 + timedelta(days=2))
        assert store.prune_requests(T0 + timedelta(days=1)) == 1
        assert store.prune_requests(T0 + timedelta(days=1)) == 0


class TestStaleRevisions:
    def test_a_stale_edit_never_overwrites_a_newer_change(self, store) -> None:
        created = store.create(A, _draft(), request_id="r1", now=T0)
        store.edit(A, created.id, _draft("first"), expected_revision=1, request_id="r2", now=T0)
        with pytest.raises(WatchRevisionConflictError) as conflict:
            store.edit(
                A, created.id, _draft("second"), expected_revision=1, request_id="r3", now=T0
            )
        assert (conflict.value.expected, conflict.value.current) == (1, 2)
        assert store.get(A, created.id).draft.name == "first"

    @pytest.mark.parametrize("action", ["pause", "delete"])
    def test_stale_pause_or_delete_is_refused(self, store, action: str) -> None:
        created = store.create(A, _draft(), request_id="r1", now=T0)
        store.edit(A, created.id, _draft("first"), expected_revision=1, request_id="r2", now=T0)
        stale = (
            (lambda: store.pause(A, created.id, now=T0, expected_revision=1))
            if action == "pause"
            else (lambda: store.delete(A, created.id, expected_revision=1))
        )
        with pytest.raises(WatchRevisionConflictError):
            stale()
        assert store.get(A, created.id).status is WatchStatus.ACTIVE


class TestRestartAndCompatibility:
    def test_state_survives_a_restart(self, db: Path) -> None:
        first = SqliteSubscriberWatchStore(db)
        kept = first.create(A, _draft(), request_id="r1", now=T0)
        paused = first.create(B, _draft("b"), request_id="r1", now=T0)
        paused = first.pause(B, paused.id, now=T0, expected_revision=1)
        first.close()

        second = SqliteSubscriberWatchStore(db)
        try:
            assert second.list(A) == (kept,)
            assert second.list(B) == (paused,)
            assert second.active_watches() == (kept,)
            # the request ids survive too: a client retry after the restart creates nothing
            assert second.create(A, _draft(), request_id="r1", now=T0) == kept
        finally:
            second.close()

    def test_file_rules_keep_working_beside_the_store(self, store) -> None:
        config = load_config(ROOT / "config" / "examples")
        rules = config.watch_rules()
        assert rules, "the sample configuration ships watches.toml"
        created = store.create(A, _draft(), request_id="r1", now=T0)
        assert all(rule.id != created.id for rule in rules)
        offer = _offer("Tênis Nike Air Force 1 '07")
        matcher = SubscriberWatchMatcher(store)
        assert [m.recipient for m in matcher.matches(offer)] == [A]


def _hold_write_lock(db: Path) -> sqlite3.Connection:
    holder = sqlite3.connect(db, isolation_level=None, timeout=0, check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    holder.execute("UPDATE subscriber_watches SET name = 'uncommitted' WHERE owner_id = ?", (A,))
    return holder


class TestLocks:
    def test_a_held_lock_fails_fast_and_changes_nothing(self, db: Path) -> None:
        store = SqliteSubscriberWatchStore(db, busy_timeout=timedelta(milliseconds=50))
        try:
            created = store.create(A, _draft(), request_id="r1", now=T0)
            holder = _hold_write_lock(db)
            try:
                with pytest.raises(WatchStoreBusyError):
                    store.create(A, _draft("b"), request_id="r2", now=T0)
                with pytest.raises(WatchStoreBusyError):
                    store.pause(A, created.id, now=T0, expected_revision=1)
                # WAL: readers still see the last committed state while the writer holds the lock
                assert store.list(A) == (created,)
                assert store.active_watches() == (created,)
            finally:
                holder.execute("ROLLBACK")
                holder.close()
            # once the lock is released the same request goes through
            assert store.create(A, _draft("b"), request_id="r2", now=T0).draft.name == "b"
            assert store.get(A, created.id).draft.name == "Sneaker"
        finally:
            store.close()

    def test_a_writer_waits_for_a_short_lock(self, db: Path) -> None:
        store = SqliteSubscriberWatchStore(db, busy_timeout=timedelta(seconds=5))
        try:
            holder = _hold_write_lock(db)
            timer = threading.Timer(0.2, lambda: holder.execute("COMMIT"))
            timer.start()
            created = store.create(A, _draft(), request_id="r1", now=T0)
            timer.join()
            holder.close()
            assert store.list(A) == (created,)
        finally:
            store.close()

    def test_opening_a_locked_new_file_reports_busy(self, tmp_path: Path) -> None:
        path = tmp_path / "locked.sqlite3"
        holder = sqlite3.connect(path, isolation_level=None, timeout=0)
        holder.execute("PRAGMA journal_mode = WAL")
        holder.execute("BEGIN EXCLUSIVE")
        holder.execute("CREATE TABLE IF NOT EXISTS hold (x)")
        try:
            with pytest.raises(WatchStoreBusyError):
                SqliteSubscriberWatchStore(path, busy_timeout=timedelta(milliseconds=50))
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        SqliteSubscriberWatchStore(path).close()  # the next open migrates normally

    def test_recovers_after_a_writer_process_dies_holding_the_lock(self, db: Path) -> None:
        store = SqliteSubscriberWatchStore(db, busy_timeout=timedelta(milliseconds=50))
        created = store.create(A, _draft(), request_id="r1", now=T0)
        store.close()
        child = subprocess.Popen(  # noqa: S603 - this interpreter, a fixed script
            [
                sys.executable,
                "-c",
                (
                    "import os, sqlite3, sys\n"
                    "c = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
                    "c.execute('BEGIN IMMEDIATE')\n"
                    'c.execute("DELETE FROM subscriber_watches")\n'
                    "print('locked', flush=True)\n"
                    "sys.stdin.readline()\n"
                    "os._exit(1)\n"
                ),
                str(db),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert child.stdout is not None
            assert child.stdout.readline().strip() == "locked"
            reopened = SqliteSubscriberWatchStore(db, busy_timeout=timedelta(milliseconds=50))
            with pytest.raises(WatchStoreBusyError):
                reopened.create(A, _draft("b"), request_id="r2", now=T0)
            assert child.stdin is not None
            child.stdin.write("die\n")
            child.stdin.flush()
            assert child.wait(timeout=10) == 1  # killed mid-transaction, never committed
            # the half-done delete is rolled back and the store accepts writes again
            assert reopened.list(A) == (created,)
            assert reopened.create(A, _draft("b"), request_id="r2", now=T0).owner == A
            reopened.close()
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            for pipe in (child.stdin, child.stdout):
                if pipe is not None:
                    pipe.close()


@pytest.mark.parametrize("words", ["invalid json", "[]", "null", '"nike"', '{"nike":1}'])
def test_invalid_active_row_keeps_last_snapshot_until_repaired(store, db, words):
    created = store.create(A, _draft(), request_id="r1", now=T0)
    matcher = SubscriberWatchMatcher(store)
    assert matcher.refresh() == (created,)
    raw = connect(db)
    try:
        raw.execute("UPDATE subscriber_watches SET required_words = ?", (words,))
        matches = matcher.matches(_offer("Nike Air Force"))
        assert [match.watch for match in matches] == [created]
        assert matcher.failures == 1
        raw.execute("""UPDATE subscriber_watches SET required_words = '["boots"]' """)
        assert matcher.matches(_offer("Nike Air Force")) == ()
        assert matcher.failures == 1
    finally:
        raw.close()


@pytest.mark.parametrize("operation", ["pause", "resume", "delete"])
def test_mutations_require_a_revision(store, operation):
    created = store.create(A, _draft(), request_id="r1", now=T0)
    mutate = getattr(store, operation)
    kwargs = {} if operation == "delete" else {"now": T0}
    with pytest.raises(TypeError, match="expected_revision"):
        mutate(A, created.id, **kwargs)
    with pytest.raises(ValueError, match="expected_revision"):
        mutate(A, created.id, expected_revision=None, **kwargs)
    assert store.get(A, created.id) == created


class TestConcurrency:
    def test_another_opener_migrates_before_begin(self, db: Path) -> None:
        waiting = connect(db)
        winner = connect(db)
        migrations = watch_store_migrations()
        completed = []

        def before_statement(sql: str) -> None:
            if not completed and sql.startswith("BEGIN"):
                completed.append(migrate(winner, migrations))

        try:
            waiting.set_trace_callback(before_statement)
            assert migrate(waiting, migrations) == len(migrations)
            assert completed == [len(migrations)]
        finally:
            waiting.close()
            winner.close()

    def test_parallel_first_open(self, db: Path) -> None:
        barrier = threading.Barrier(8)

        def open_store(index: int) -> None:
            barrier.wait(timeout=10)
            local = SqliteSubscriberWatchStore(db)
            try:
                local.create(A, _draft(), request_id=f"r{index}", now=T0)
            finally:
                local.close()

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(open_store, range(8)))
        check = SqliteSubscriberWatchStore(db)
        try:
            assert len(check.list(A)) == 8
        finally:
            check.close()

    def test_parallel_creates_from_many_connections_lose_nothing(self, db: Path) -> None:
        SqliteSubscriberWatchStore(db).close()
        barrier = threading.Barrier(8)
        errors: list[BaseException] = []

        def work(owner_number: int) -> None:
            local = SqliteSubscriberWatchStore(db, busy_timeout=timedelta(seconds=10))
            try:
                barrier.wait()
                for i in range(10):
                    local.create(
                        f"owner-{owner_number}", _draft(f"w{i}"), request_id=f"r{i}", now=T0
                    )
            except BaseException as error:  # pragma: no cover - reported below
                errors.append(error)
            finally:
                local.close()

        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert errors == []
        check = SqliteSubscriberWatchStore(db)
        try:
            assert all(len(check.list(f"owner-{n}")) == 10 for n in range(8))
            assert len(check.active_watches()) == 80
        finally:
            check.close()

    def test_two_concurrent_edits_of_one_revision_keep_exactly_one(self, db: Path) -> None:
        setup = SqliteSubscriberWatchStore(db)
        created = setup.create(A, _draft(), request_id="r1", now=T0)
        setup.close()
        barrier = threading.Barrier(2)
        outcomes: list[str] = []
        lock = threading.Lock()

        def edit(name: str) -> None:
            local = SqliteSubscriberWatchStore(db, busy_timeout=timedelta(seconds=10))
            try:
                barrier.wait()
                local.edit(
                    A, created.id, _draft(name), expected_revision=1, request_id=name, now=T0
                )
                result = name
            except WatchRevisionConflictError:
                result = "conflict"
            finally:
                local.close()
            with lock:
                outcomes.append(result)

        threads = [threading.Thread(target=edit, args=(n,)) for n in ("left", "right")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(outcomes).count("conflict") == 1
        winner = next(o for o in outcomes if o != "conflict")
        check = SqliteSubscriberWatchStore(db)
        try:
            final = check.get(A, created.id)
            assert (final.draft.name, final.revision) == (winner, 2)
        finally:
            check.close()

    def test_matching_continues_while_a_subscriber_edits(self, db: Path) -> None:
        store = SqliteSubscriberWatchStore(db, busy_timeout=timedelta(milliseconds=50))
        try:
            store.create(A, _draft(), request_id="r1", now=T0)
            matcher = SubscriberWatchMatcher(store)
            offer = _offer("Tênis Nike Air Force 1")
            holder = _hold_write_lock(db)
            try:
                assert [m.recipient for m in matcher.matches(offer)] == [A]
            finally:
                holder.execute("COMMIT")
                holder.close()
            assert matcher.failures == 0
            # the committed rename does not change what the watch matches
            assert [m.recipient for m in matcher.matches(offer)] == [A]
        finally:
            store.close()


def test_family_selection_round_trip_and_recipient_dedup(db):
    from dataclasses import replace

    from uirasu.app.watch_suggestions import Alias, Publication, refresh, suggest
    from uirasu.domain.watch_evidence import VariantIdentity

    fields = {
        "name": "shoe",
        "required_words": ["runner", "white", "42"],
        "excluded_words": ["case"],
        "max_price": "400",
        "retailers": ["amazon"],
        "niches": ["fashion"],
    }
    store = SqliteSubscriberWatchStore(db)
    service = SubscriberWatches(store, MARKET_BR)
    draft = service.draft(fields)
    aliases = [
        Alias(
            ("runner", color, "42"),
            VariantIdentity("runner", MARKET_BR, "new", color=color, size="42"),
        )
        for color in ("white", "black")
    ]
    data = {
        alias: [
            Publication(
                replace(
                    _offer(
                        " ".join(alias.words),
                        f"{369 + i},00" if i < 3 and alias == aliases[1] else f"{500 + i},00",
                    ),
                    observed_at=T0 - timedelta(days=i),
                ),
                str(i),
                "fashion",
            )
            for i in range(14)
        ]
        for alias in aliases
    }
    snapshot = refresh(draft.criteria, data, as_of=T0, checkpoint=1)
    preview = suggest(A, draft, 1, aliases, snapshot, as_of=T0)
    selection = preview.accept(A, draft, 1, choices=(1,))
    with pytest.raises(ValueError, match="owner"):
        service.create(B, fields, request_id="wrong", selection=selection)
    watch = service.create(A, fields, request_id="create", selection=selection)
    assert service.create(A, fields, request_id="create", selection=selection) == watch
    store.close()
    reopened = SqliteSubscriberWatchStore(db)
    try:
        service = SubscriberWatches(reopened, MARKET_BR)
        assert service.list(A) == (watch,)
        assert service.list(B) == ()
        black = _offer("runner black 42")
        white = _offer("runner white 42")
        assert watch.matches(black, niche="fashion")
        assert watch.matches(white, niche="fashion")
        assert not watch.matches(black, niche="other")
        assert not watch.matches(replace(black, store="other"), niche="fashion")
        for title in ["runner black 41", "runner black 42 case", "runner red 42"]:
            assert not watch.matches(_offer(title), niche="fashion")
        assert not watch.matches(_offer("runner black 42", "401,00"), niche="fashion")
        for owner in (A, B):
            service.create(
                owner, {"name": "other", "required_words": ["runner"]}, request_id="other"
            )
        matches = SubscriberWatchMatcher(reopened).matches(black, niche="fashion")
        assert sorted(m.recipient for m in matches) == [A, B]
        # Editing only the ceiling keeps the family; new words drop it.
        cheaper = service.edit(
            A,
            watch.id,
            {**fields, "max_price": "390"},
            expected_revision=watch.revision,
            request_id="ceiling",
        )
        assert cheaper.draft.variants == watch.draft.variants
        assert cheaper.matches(_offer("runner black 42", "389,00"), niche="fashion")
        renamed = service.edit(
            A,
            watch.id,
            {**fields, "required_words": ["runner", "white", "43"]},
            expected_revision=cheaper.revision,
            request_id="words",
        )
        assert renamed.draft.variants == ()
        edited = service.edit(
            A,
            watch.id,
            fields,
            expected_revision=renamed.revision,
            request_id="remove",
            selection=preview.accept(A, draft, 1, choices=()),
        )
        assert not edited.matches(black, niche="fashion")
        assert edited.matches(white, niche="fashion")
    finally:
        reopened.close()
