"""The read-only database and stdio boundary (ADRs 0014, 0022)."""

import asyncio
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.adapters.sqlite_migrations import MigrationError, connect, connect_readonly, migrate
from uirasu.adapters.sqlite_repository import SqlitePriceHistoryRepository
from uirasu.app.deal_queries import DealQueries
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.ports.price_history import PriceObservation


def test_readonly(tmp_path: Path) -> None:
    path = tmp_path / "a?mode=rwc"
    with pytest.raises(sqlite3.OperationalError):
        connect_readonly(path)
    assert not path.exists()
    with closing(connect(path)) as db:
        with pytest.raises(MigrationError, match="schema version"):
            connect_readonly(path)
        migrate(db)
        key = ProductKey(ProductKeyKind.NATIVE, "demo:a")
        for i in (2, 1, 3):
            post = json.dumps(
                {
                    "market": ["BR", "BRL", "pt-BR"],
                    "product_key": str(key),
                    "url": f"https://demo.example/{i}" if i != 3 else None,
                }
            )
            db.execute(
                "INSERT INTO offer_posts(source,post_id,posted_at,offer) VALUES ('demo',?,?,?)",
                (str(i), str(i), post),
            )
    original = path.read_bytes()
    with closing(connect_readonly(path)) as db:
        assert db.execute("PRAGMA query_only").fetchone() == (1,)
        assert (
            SqlitePriceHistoryRepository(db).latest_urls((key,), MARKET_BR)[key].value
            == "https://demo.example/2"
        )
        db.execute("PRAGMA query_only=OFF")
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM offer_posts")
    assert path.read_bytes() == original


def test_stdio(tmp_path: Path) -> None:
    sdk = pytest.importorskip("mcp")
    path = tmp_path / "demo.db"
    with closing(connect(path)) as db:
        migrate(db)

    async def check() -> None:
        args = ["-m", "uirasu.mcp", "--database", str(path), "--config", "config/examples"]
        from mcp.client.stdio import stdio_client

        # The SDK's default errlog is the sys.stderr of its first import, which mutmut's next
        # pytest run in the same process has already closed.
        parameters = sdk.StdioServerParameters(command=sys.executable, args=args)
        async with sdk.Client(stdio_client(parameters, errlog=sys.stderr)) as client:
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == {
                "search_offers",
                "get_price_history",
                "check_resale_margin",
            }
            assert all(
                t.annotations.read_only_hint and t.input_schema and t.output_schema for t in tools
            )
            assert not (await client.list_resources()).resources

    asyncio.run(check())


def test_base_without_sdk() -> None:
    code = """
import sys
sys.modules['mcp']=None
import uirasu, uirasu.app.engine, uirasu.app.deal_assistant, uirasu.adapters.sqlite_repository
import uirasu.mcp.server
"""
    result = subprocess.run(  # noqa: S603 - fixed interpreter and inline imports
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert result.returncode
    assert "uirasu[mcp]" in result.stderr


def test_entrypoint_uses_readonly_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("mcp")
    from unittest.mock import patch

    from uirasu.mcp import __main__

    path = tmp_path / "mock.db"
    with closing(connect(path)) as db:
        migrate(db)
    monkeypatch.setattr(
        sys, "argv", ["uirasu.mcp", "--config", "config/examples", "--database", str(path)]
    )
    with patch.object(__main__, "create_server") as factory:
        __main__.main()
        factory.return_value.run.assert_called_once_with(transport="stdio")
        db = factory.call_args.args[0].repository.connection
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            db.execute("SELECT 1")


def test_one_post_scan_per_page_and_link_in_window(tmp_path: Path) -> None:
    path = tmp_path / "links.db"
    now = datetime(2025, 1, 1, tzinfo=UTC)
    with closing(connect(path)) as db:
        migrate(db)
        repo = SqlitePriceHistoryRepository(db)
        for i in range(3):
            key = ProductKey(ProductKeyKind.NATIVE, f"demo:{i}")
            repo.upsert_product(key, "Cube", MARKET_BR, now)
            repo.record(PriceObservation(key, Money(Decimal("5"), "BRL"), now, "demo"))
            post = json.dumps(
                {
                    "market": ["BR", "BRL", "pt-BR"],
                    "product_key": str(key),
                    "url": f"https://demo.example/{i}",
                }
            )
            db.execute(
                "INSERT INTO offer_posts(source,post_id,posted_at,offer) VALUES ('demo',?,?,?)",
                (str(i), now.isoformat(), post),
            )
    with closing(connect_readonly(path)) as db:
        statements: list[str] = []
        db.set_trace_callback(statements.append)
        queries = DealQueries(SqlitePriceHistoryRepository(db), clock=lambda: now)
        matches = queries.search_offers("cube", MARKET_BR).matches
        assert [m.url for m in matches] == [f"https://demo.example/{i}" for i in range(3)]
        assert len([sql for sql in statements if "offer_posts" in sql]) == 1
        assert queries.get_price_history(key, MARKET_BR, 1).summary.url == "https://demo.example/2"


def test_timeout_interrupts_and_joins_sqlite_before_next_question(tmp_path: Path) -> None:
    from uirasu.app.deal_assistant import DealAssistant
    from uirasu.app.deal_queries import Matches
    from uirasu.domain.money import Market

    class SlowQueries(DealQueries):
        def search_offers(self, query: str, market: Market, limit: int | None = 10) -> Matches:
            if query == "slow":
                try:
                    db.execute(
                        "WITH RECURSIVE seq(n) AS (VALUES(0) UNION ALL "
                        "SELECT n+1 FROM seq WHERE n<10000000) SELECT sum(n) FROM seq"
                    ).fetchone()
                except sqlite3.OperationalError as exc:
                    errors.append(exc.sqlite_errorcode)
                    raise
            return super().search_offers(query, market, limit)

    async def check() -> None:
        bot = DealAssistant(
            SlowQueries(SqlitePriceHistoryRepository(db)), timeout=0.1, interrupt=db.interrupt
        )
        answer = await bot.ask("slow", MARKET_BR)
        assert answer.text == "Consulta indisponível."
        assert errors == [sqlite3.SQLITE_INTERRUPT]
        following = await bot.ask("cube", MARKET_BR)
        assert following.product.title == "Cube"

    errors: list[int] = []
    path = tmp_path / "interrupt.db"
    with closing(connect(path)) as db:
        migrate(db)
        repo = SqlitePriceHistoryRepository(db)
        key = ProductKey(ProductKeyKind.NATIVE, "demo:cube")
        now = datetime(2025, 1, 1, tzinfo=UTC)
        repo.upsert_product(key, "Cube", MARKET_BR, now)
        repo.record(PriceObservation(key, Money(Decimal("5"), "BRL"), now, "demo"))
    with closing(connect_readonly(path)) as db:
        asyncio.run(check())
