"""Contract tests for the CouponRepository port (issue #192, ADR 0070, ADR 0071).

They run against the in-memory reference implementation and the SQLite adapter, which share one
contract: a Coupon is live until its written validity (or 24 h after it was first seen), can be
published to many Destinations, and is ended once. The SQLite-only tests check that the state
survives a restart and that a version 0003 database upgrades to 0004 without losing data.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.adapters.memory_coupon_repository import InMemoryCouponRepository
from uirasu.adapters.sqlite_migrations import bundled_migrations, connect, migrate
from uirasu.adapters.sqlite_repository import SqliteCouponRepository
from uirasu.domain.coupon import Coupon
from uirasu.domain.money import Money
from uirasu.ports.coupon_repository import (
    CouponRepository,
    StoredCoupon,
    UnknownCouponError,
)
from uirasu.ports.offer_repository import Publication

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def brl(amount: str) -> Money:
    return Money(Decimal(amount), "BRL")


def amount_coupon(code: str, *, valid_until: datetime | None = None) -> Coupon:
    return Coupon(
        "mercado_livre",
        code,
        brl("30"),
        brl("299"),
        valid_until=valid_until,
    )


def percent_coupon(code: str, *, valid_until: datetime | None = None) -> Coupon:
    return Coupon("shopee", code, Decimal("15"), brl("150"), brl("50"), valid_until)


# ---------------------------------------------------------------------------- contract checks


def check_coupon_repository_contract(make: Callable[[], CouponRepository]) -> None:
    """What every CouponRepository adapter must do."""
    repository = make()
    assert isinstance(repository, CouponRepository)

    # Saved and read back with its facts, and live until 24 h after it was first seen.
    plain = amount_coupon("MELI0001")
    stored = repository.save(plain, source="example", post_id="42", seen_at=T0)
    assert isinstance(stored, StoredCoupon)
    assert isinstance(stored.id, int)
    assert (stored.coupon, stored.source, stored.post_id) == (plain, "example", "42")
    assert stored.first_seen == T0
    assert stored.ended_at is None
    assert stored.publications == ()
    assert stored.expires_at == T0 + DAY

    live = repository.find_live("mercado_livre", "MELI0001", T0)
    assert live is not None
    assert live.id == stored.id
    assert repository.find_live("mercado_livre", "MELI0001", T0 + DAY - timedelta(seconds=1))
    assert repository.find_live("mercado_livre", "MELI0001", T0 + DAY) is None
    assert repository.find_live("mercado_livre", "UNKNOWN1", T0) is None
    assert repository.find_live("amazon", "MELI0001", T0) is None

    # A written validity is the expiry.
    dated_coupon = amount_coupon("MELI0002", valid_until=T0 + 5 * DAY)
    dated = repository.save(dated_coupon, source="example", post_id="43", seen_at=T0)
    assert dated.expires_at == T0 + 5 * DAY
    assert repository.find_live("mercado_livre", "MELI0002", T0 + 5 * DAY - timedelta(seconds=1))
    assert repository.find_live("mercado_livre", "MELI0002", T0 + 5 * DAY) is None

    # A percentage discount keeps its exact Decimal, its minimum purchase, and its cap.
    percent = percent_coupon("SHOP0015", valid_until=T0 + 5 * DAY)
    percent_stored = repository.save(percent, source="example", post_id="43", seen_at=T0)
    live_percent = repository.find_live("shopee", "SHOP0015", T0 + HOUR)
    assert live_percent is not None
    assert live_percent.coupon == percent

    # An ended Coupon is no longer live, and ending is idempotent (the first time stays).
    ended_coupon = amount_coupon("MELI0003")
    ended = repository.save(ended_coupon, source="example", post_id="44", seen_at=T0)
    repository.end(ended.id, T0 + HOUR)
    repository.end(ended.id, T0 + 2 * HOUR)
    assert repository.find_live("mercado_livre", "MELI0003", T0 + HOUR) is None
    after_end = repository.by_post("example", "44")
    assert [c.ended_at for c in after_end] == [T0 + HOUR]

    # Without a written validity a later post is live on its own window.
    late = repository.save(
        amount_coupon("MELI0004"), source="example", post_id="45", seen_at=T0 + 2 * DAY
    )
    assert repository.find_live("mercado_livre", "MELI0004", T0 + 2 * DAY + HOUR)

    # expired(now) lists the not-ended Coupons whose expiry is at or before now.
    assert {c.id for c in repository.expired(T0 + DAY)} == {stored.id}
    assert {c.id for c in repository.expired(T0 + 6 * DAY)} == {
        stored.id,
        dated.id,
        percent_stored.id,
        late.id,
    }

    # Publications are kept in order under their Coupon.
    first = Publication("public-hw", "msg-1", T0)
    second = Publication("general", "msg-2", T0 + timedelta(minutes=5))
    repository.add_publication(stored.id, first)
    repository.add_publication(stored.id, second)
    published = repository.by_post("example", "42")
    assert len(published) == 1
    assert published[0].publications == (first, second)
    with pytest.raises(UnknownCouponError):
        repository.add_publication(999_999, first)

    # by_post returns only the Coupons that post brought first.
    assert {c.id for c in repository.by_post("example", "43")} == {
        dated.id,
        percent_stored.id,
    }
    assert repository.by_post("example", "42")[0].id == stored.id
    assert repository.by_post("other", "42") == ()

    # Times come back in UTC, whatever offset they were given with.
    brasilia = datetime(2026, 12, 15, 9, 0, tzinfo=timezone(timedelta(hours=-3)))
    shifted = repository.save(
        amount_coupon("MELI0005"), source="example", post_id="46", seen_at=brasilia
    )
    assert shifted.first_seen == T0
    assert shifted.first_seen.utcoffset() == timedelta(0)


# ---------------------------------------------------------------------------- factories


def _memory_repository() -> CouponRepository:
    return InMemoryCouponRepository()


def _sqlite_repository() -> CouponRepository:
    connection = connect(":memory:")
    migrate(connection)
    return SqliteCouponRepository(connection)


# ---------------------------------------------------------------------------- tests


@pytest.mark.contract
@pytest.mark.parametrize(
    "make",
    [_memory_repository, _sqlite_repository],
    ids=["memory", "sqlite"],
)
def test_coupon_repository_honours_the_contract(make: Callable[[], CouponRepository]) -> None:
    check_coupon_repository_contract(make)


@pytest.mark.contract
def test_unknown_coupon_error_is_a_lookup_error() -> None:
    assert issubclass(UnknownCouponError, LookupError)


@pytest.mark.contract
def test_classes_without_the_methods_are_not_coupon_repositories() -> None:
    class Nothing:
        pass

    assert not isinstance(Nothing(), CouponRepository)


@pytest.mark.contract
def test_sqlite_coupon_repository_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "coupons.db"
    connection = connect(path)
    migrate(connection)
    repository = SqliteCouponRepository(connection)
    coupon = amount_coupon("MELI0001", valid_until=T0 + 5 * DAY)
    stored = repository.save(coupon, source="example", post_id="42", seen_at=T0)
    first = Publication("public-hw", "msg-1", T0)
    second = Publication("general", "msg-2", T0 + timedelta(minutes=5))
    repository.add_publication(stored.id, first)
    repository.add_publication(stored.id, second)
    connection.close()

    connection = connect(path)
    migrate(connection)
    repository = SqliteCouponRepository(connection)
    live = repository.find_live("mercado_livre", "MELI0001", T0 + HOUR)
    assert live is not None
    assert live.coupon == coupon
    assert live.first_seen == T0
    assert live.publications == (first, second)


@pytest.mark.contract
def test_a_version_3_database_upgrades_to_4_and_keeps_its_data() -> None:
    connection = connect(":memory:")
    assert migrate(connection, bundled_migrations()[:3]) == 3
    admitted_at = "2026-12-15T12:00:00.000000+00:00"
    connection.execute(
        "INSERT INTO dedup_admissions VALUES (?, ?, ?, ?)",
        ("native:amazon:B0BBWH1R8H", "299.9", "BRL", admitted_at),
    )

    assert migrate(connection) == 5
    row = connection.execute(
        "SELECT product_key, amount_key, currency, admitted_at FROM dedup_admissions"
    ).fetchone()
    assert row == ("native:amazon:B0BBWH1R8H", "299.9", "BRL", admitted_at)
    repository = SqliteCouponRepository(connection)
    repository.save(amount_coupon("MELI0001"), source="example", post_id="42", seen_at=T0)
    assert repository.find_live("mercado_livre", "MELI0001", T0) is not None


@pytest.mark.parametrize("make", [_memory_repository, _sqlite_repository], ids=["memory", "sqlite"])
def test_wrong_inputs_are_refused(make: Callable[[], CouponRepository]) -> None:
    repository = make()
    stored = repository.save(amount_coupon("MELI0009"), source="example", post_id="9", seen_at=T0)
    with pytest.raises(TypeError, match="Publication"):
        repository.add_publication(stored.id, "msg-1")  # type: ignore[arg-type]
    with pytest.raises(UnknownCouponError):
        repository.end(stored.id + 100, T0)
    with pytest.raises(ValueError, match="now"):
        repository.find_live("mercado_livre", "MELI0009", datetime(2026, 12, 15))


def test_sqlite_refuses_what_is_not_a_coupon() -> None:
    with pytest.raises(TypeError, match="Coupon"):
        _sqlite_repository().save("MELI", source="example", post_id="1", seen_at=T0)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"id": 0}, ValueError),
        ({"id": True}, ValueError),
        ({"coupon": "MELI"}, TypeError),
        ({"source": "Example"}, ValueError),
        ({"first_seen": datetime(2026, 12, 15)}, ValueError),
        ({"ended_at": datetime(2026, 12, 15)}, ValueError),
    ],
)
def test_stored_coupon_checks_its_fields(kwargs: dict[str, object], error: type[Exception]) -> None:
    fields: dict[str, object] = {
        "id": 1,
        "coupon": amount_coupon("MELI0010"),
        "source": "example",
        "post_id": "1",
        "first_seen": T0,
    }
    fields.update(kwargs)
    with pytest.raises(error):
        StoredCoupon(**fields)  # type: ignore[arg-type]
