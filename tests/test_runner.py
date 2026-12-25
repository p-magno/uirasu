"""The resilient runner, retries, and redacted JSON logs (issue #57)."""

from __future__ import annotations

import asyncio
import io
import json
import logging
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from uirasu.__main__ import main as module_main
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.sqlite_repository import SqliteCouponRepository
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.app.log import REDACTED, JsonFormatter, configure, redact
from uirasu.app.retry import RetryPolicy
from uirasu.app.runner import (
    COUPON_CLOCK_SECONDS,
    RunReport,
    build_engine,
    expire_coupons_forever,
    main,
    run_forever,
    run_once,
)
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.money import MARKET_BR
from uirasu.domain.offer import OfferNormalizer, RawOffer
from uirasu.domain.routing import Destination
from uirasu.ports.http_client import RobotsDisallowedError, TransportError
from uirasu.ports.publisher import AlertMessage
from uirasu.ports.source import SourceEvent, SourcePost

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CONFIG = load_config(DEFAULT_CONFIG)


async def no_sleep(_: float) -> None:
    return None


def post(post_id: str, title: str, price: str = "199,90") -> SourcePost:
    raw = RawOffer(
        title=title,
        price=price,
        source="example",
        observed_at=T0,
        url=f"https://www.kabum.com.br/produto/9100{post_id}/item",
        store="kabum",
    )
    return SourcePost("example", post_id, T0, raw)


class ScriptedSource:
    id = "example"

    def __init__(self, *events: SourceEvent, fail: BaseException | None = None) -> None:
        self.script = events
        self.fail = fail
        self.passes = 0

    async def events(self) -> AsyncIterator[SourceEvent]:
        self.passes += 1
        for event in self.script:
            yield event
        if self.fail is not None:
            raise self.fail


class Flaky(TerminalPublisher):
    """Times out ``failures`` times, then publishes."""

    def __init__(self, failures: int) -> None:
        super().__init__(io.StringIO())
        self.failures = failures
        self.attempts = 0

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise TransportError("timed out", url="https://discord.example/webhook")
        return await super().publish(destination, message)


def engine(publisher: TerminalPublisher | None = None) -> Engine:
    return Engine(
        CONFIG,
        {"terminal": publisher or TerminalPublisher(io.StringIO())},
        InMemoryOfferRepository(),
        retry=RetryPolicy(sleep=no_sleep),
    )


@pytest.fixture
def logs() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure(logging.INFO, stream)
    yield stream
    logging.getLogger().handlers.clear()


def entries(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_retries_transient_error_then_succeeds(logs: io.StringIO) -> None:
    publisher = Flaky(failures=2)
    report = asyncio.run(
        run_once(ScriptedSource(post("1", "Water Cooler 240mm ARGB")), engine(publisher))
    )
    assert report == RunReport(handled=1, malformed=0)
    assert publisher.attempts == 3  # two timeouts, then published: the offer is not dropped
    assert "terminal-1" in publisher._shown
    retries = [e for e in entries(logs) if e["message"] == "transient failure, retrying"]
    assert [e["attempt"] for e in retries] == [1, 2]


def test_when_retries_run_out_the_failure_is_logged_and_the_batch_goes_on(
    logs: io.StringIO,
) -> None:
    publisher = Flaky(failures=3)
    eng = engine(publisher)
    source = ScriptedSource(post("1", "Water Cooler 240mm ARGB"), post("2", "SSD NVMe 2TB Gen4"))
    report = asyncio.run(run_once(source, eng))
    assert report == RunReport(handled=1, malformed=0, failed=1)
    (error,) = [e for e in entries(logs) if e["message"] == "publishing failed after retries"]
    assert (error["post_id"], error["error_type"]) == ("1", "TransportError")
    # The post kept no publication; replaying it publishes what is missing, once.
    asyncio.run(eng.handle(post("1", "Water Cooler 240mm ARGB")))
    asyncio.run(eng.handle(post("1", "Water Cooler 240mm ARGB")))
    assert eng.notes[-2:] == [
        "example/1: replayed post, missing publications done",
        "example/1: replayed post, skipped",
    ]
    stored = eng.offers.get("example", "1")
    assert stored is not None
    assert len(stored.publications) == 1


def test_unexpected_errors_are_logged_and_raised(logs: io.StringIO) -> None:
    class Broken(TerminalPublisher):
        async def publish(self, destination: Destination, message: AlertMessage) -> str:
            raise KeyError("bug")

    with pytest.raises(KeyError):
        asyncio.run(
            run_once(ScriptedSource(post("1", "Water Cooler 240mm ARGB")), engine(Broken()))
        )
    failed = [e for e in entries(logs) if e["message"] == "event failed"]
    assert failed[0]["post_id"] == "1"
    assert "KeyError" in str(failed[0]["error"])


def test_an_internal_offer_error_is_not_mistaken_for_a_malformed_post() -> None:
    from uirasu.domain.offer import OfferError

    eng = engine()

    def broken_decision(*_: object) -> None:
        raise OfferError("a bug building an Offer")

    eng._decide = broken_decision  # type: ignore[method-assign]
    with pytest.raises(OfferError):
        asyncio.run(run_once(ScriptedSource(post("1", "Water Cooler 240mm ARGB")), eng))


def test_logs_and_continues_on_malformed_offer(logs: io.StringIO) -> None:
    source = ScriptedSource(
        post("1", "Water Cooler 240mm ARGB"),
        post("2", "Fonte Gamer 650W", price="cento e dez reais"),
        post("3", "SSD NVMe 2TB Gen4"),
    )
    report = asyncio.run(run_once(source, engine()))
    assert report == RunReport(handled=2, malformed=1, failed=0)
    (error,) = [e for e in entries(logs) if e["level"] == "error"]
    assert (error["message"], error["source"], error["post_id"]) == (
        "malformed offer skipped",
        "example",
        "2",
    )


def test_a_link_too_long_for_a_message_skips_the_post_and_the_batch_goes_on(
    logs: io.StringIO,
) -> None:
    long_link = post("1", "Water Cooler 240mm ARGB")
    raw = replace(long_link.offer, url=f"{long_link.offer.url}?unknown={'x' * 1000}")
    source = ScriptedSource(replace(long_link, offer=raw), post("2", "SSD NVMe 2TB Gen4"))
    publisher = TerminalPublisher(stream=io.StringIO())
    eng = engine(publisher)
    report = asyncio.run(run_once(source, eng))
    assert report == RunReport(handled=2)  # the second post still goes out
    assert len(publisher._shown) == 1
    (warning,) = [e for e in entries(logs) if e["message"] == "link too long, not published"]
    assert (warning["source"], warning["post_id"]) == ("example", "1")
    assert any("link too long" in note for note in eng.notes)


def test_a_coupon_too_long_for_a_message_is_a_malformed_post() -> None:
    huge = post("1", "Water Cooler 240mm ARGB")
    huge = replace(huge, offer=replace(huge.offer, coupon="C" * 301))
    report = asyncio.run(run_once(ScriptedSource(huge, post("2", "SSD NVMe 2TB Gen4")), engine()))
    assert report == RunReport(handled=1, malformed=1)


def test_an_offer_already_stored_with_a_long_coupon_can_still_be_read() -> None:
    # The limit is for new posts: a stored Offer that no longer loads would stop the engine.
    raw = replace(post("1", "Water Cooler 240mm ARGB").offer, coupon="C" * 300)
    offer = OfferNormalizer(MARKET_BR).normalize(raw)
    assert replace(offer, coupon="C" * 500).coupon == "C" * 500


def test_gateway_refusals_are_not_retried() -> None:
    calls = 0

    async def refused() -> None:
        nonlocal calls
        calls += 1
        raise RobotsDisallowedError("disallowed", url="https://x.example/")

    with pytest.raises(RobotsDisallowedError):
        asyncio.run(RetryPolicy(sleep=no_sleep).call(refused, what="fetch"))
    assert calls == 1


def test_retry_waits_with_the_last_delay_when_attempts_exceed_delays() -> None:
    waits: list[float] = []

    async def record(delay: float) -> None:
        waits.append(delay)

    async def always() -> None:
        raise TimeoutError

    with pytest.raises(TimeoutError):
        asyncio.run(RetryPolicy(attempts=4, delays=(1.0, 3.0), sleep=record).call(always, what="x"))
    assert waits == [1.0, 3.0, 3.0]
    with pytest.raises(TimeoutError):
        asyncio.run(RetryPolicy(attempts=2, delays=(), sleep=record).call(always, what="x"))
    assert waits[-1] == 0.0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"attempts": 0}, "attempts"),
        ({"attempts": True}, "attempts"),
        ({"delays": (-1,)}, "delays"),
    ],
)
def test_invalid_retry_policy(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        RetryPolicy(**kwargs)  # type: ignore[arg-type]


def test_run_forever_restarts_after_an_end_and_a_transient_failure(logs: io.StringIO) -> None:
    waits: list[float] = []

    async def record(delay: float) -> None:
        waits.append(delay)

    source = ScriptedSource(post("1", "Water Cooler 240mm ARGB"), fail=ConnectionError("dropped"))
    asyncio.run(run_forever(source, engine(), restart_delay=5, sleep=record, passes=2))
    assert source.passes == 2
    assert waits == [5]
    assert any(e["message"] == "source failed transiently, restarting" for e in entries(logs))


@pytest.mark.parametrize("delay", [0, -1, True])
def test_restart_delay_must_be_positive(delay: object) -> None:
    with pytest.raises(ValueError, match="restart_delay"):
        asyncio.run(run_forever(ScriptedSource(), engine(), restart_delay=delay, passes=1))  # type: ignore[arg-type]


def test_run_forever_stops_on_other_errors() -> None:
    source = ScriptedSource(fail=RuntimeError("bug"))
    with pytest.raises(RuntimeError):
        asyncio.run(run_forever(source, engine(), sleep=no_sleep, passes=3))
    assert source.passes == 1


class TestRedaction:
    @pytest.mark.parametrize(
        ("text", "kept", "gone"),
        [
            ("Authorization: Bearer abc.def-123", "Authorization:", "abc.def-123"),
            ("bot 1234567890:AAH5xY9fake-token-value_0123456789ab ok", "bot", "AAH5xY9fake"),
            ("key sk-1234567890abcdefXYZ", "key", "sk-1234567890"),
            ("ghp_abcdefghijklmnopqrstuvwxyz1234 leaked", "leaked", "ghp_abcdef"),
            ("https://api.example/x?id=1&access_token=SECRET&page=2", "page=2", "SECRET"),
            ("https://x.example/?api_key=K&sig=1", "sig=1", "=K"),
            (
                "POST https://api.telegram.org/bot123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw/send",
                "/send",
                "AAHdq",
            ),
            ("https://u:p4ss@host.example/x", "host.example", "p4ss"),
            ("Authorization: Basic dXNlcjpwYXNz", "Authorization", "dXNlcjpwYXNz"),
            ("X-Api-Key: abcd1234efgh5678", "X-Api-Key", "abcd1234"),
            ("login with password=hunter2 now", "now", "hunter2"),
            ("https://discord.com/api/webhooks/123456/AbCdEf-gh_ij", "123456", "AbCdEf"),
        ],
    )
    def test_secrets_in_text(self, text: str, kept: str, gone: str) -> None:
        cleaned = redact(text)
        assert kept in cleaned
        assert gone not in cleaned
        assert REDACTED in cleaned

    def test_secret_fields_and_nested_values(self, logs: io.StringIO) -> None:
        logging.getLogger("t").info(
            "sent to %s",
            "https://hook.example/?token=abc",
            extra={
                "bot_token": "anything",
                "headers": {"Authorization": "Bearer x", "Accept": "text/html"},
                "urls": ["https://x.example/?password=p"],
                "count": 3,
                "ok": True,
                "missing": None,
                "path": Path("data/x"),
            },
        )
        (entry,) = entries(logs)
        assert entry["message"] == f"sent to https://hook.example/?token={REDACTED}"
        assert entry["bot_token"] == REDACTED
        assert entry["headers"] == {"Authorization": REDACTED, "Accept": "text/html"}
        assert entry["urls"] == [f"https://x.example/?password={REDACTED}"]
        assert (entry["count"], entry["ok"], entry["missing"], entry["path"]) == (
            3,
            True,
            None,
            "data/x",
        )

    def test_tracebacks_are_redacted(self) -> None:
        try:
            raise ValueError("call failed with Bearer topsecret123")
        except ValueError:
            record = logging.LogRecord("t", logging.ERROR, "", 0, "boom", None, None)
            import sys

            record.exc_info = sys.exc_info()
        entry = json.loads(JsonFormatter().format(record))
        assert "topsecret123" not in entry["error"]


class TestCommandLine:
    def test_run_once_on_the_sample(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--config", str(DEFAULT_CONFIG), "--once", "--affiliator", "example"]) == 0
        assert "?tag=demo-20" in capsys.readouterr().out
        logging.getLogger().handlers.clear()

    def test_without_a_source_plugin(self, tmp_path: Path) -> None:
        import shutil

        shutil.copytree(DEFAULT_CONFIG, tmp_path / "c")
        text = (tmp_path / "c" / "sources.toml").read_text(encoding="utf-8")
        (tmp_path / "c" / "sources.toml").write_text(
            text.replace('plugin = "example"', ""), encoding="utf-8"
        )
        with pytest.raises(SystemExit):
            main(["--config", str(tmp_path / "c"), "--once"])
        logging.getLogger().handlers.clear()

    def test_build_engine_loads_every_named_plugin(self) -> None:
        engine, sources = build_engine(DEFAULT_CONFIG, None)
        assert [s.id for s in sources] == ["example"]
        assert engine.affiliator is None

    def test_module_entry_point(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert module_main([]) == 2
        assert "usage" in capsys.readouterr().err
        assert module_main(["run", "--config", str(DEFAULT_CONFIG), "--once"]) == 0
        logging.getLogger().handlers.clear()

    def test_restart_delay_option_must_be_positive(self) -> None:
        with pytest.raises(SystemExit):
            main(["--config", str(DEFAULT_CONFIG), "--restart-delay", "0"])

    def test_run_forever_from_the_command_line(self, monkeypatch: pytest.MonkeyPatch) -> None:
        seen: list[float] = []

        async def fake_forever(source: object, engine: object, *, restart_delay: float) -> None:
            seen.append(restart_delay)

        monkeypatch.setattr("uirasu.app.runner.run_forever", fake_forever)
        assert main(["--config", str(DEFAULT_CONFIG), "--restart-delay", "7"]) == 0
        assert seen == [7.0]
        logging.getLogger().handlers.clear()


def test_a_source_without_aclose_is_read_to_the_end() -> None:
    class Plain:
        id = "example"

        def __init__(self) -> None:
            self.items: list[SourceEvent] = [post("1", "Water Cooler 240mm ARGB")]

        def events(self) -> Plain:
            return self

        def __aiter__(self) -> Plain:
            return self

        async def __anext__(self) -> SourceEvent:
            if not self.items:
                raise StopAsyncIteration
            return self.items.pop()

    assert asyncio.run(run_once(Plain(), engine())) == RunReport(handled=1, malformed=0)  # type: ignore[arg-type]


def test_a_replayed_duplicate_is_still_skipped() -> None:
    eng = engine()
    first = post("1", "Water Cooler 240mm ARGB")
    duplicate = SourcePost("example", "2", T0, first.offer)
    for event in (first, duplicate, duplicate):
        asyncio.run(eng.handle(event))
    assert eng.notes == [
        "example/2: duplicate offer, skipped",
        "example/2: replayed post, skipped",
    ]


def test_the_price_history_records_every_admitted_offer_and_flags_bugs() -> None:
    from uirasu.adapters.example_source import ExampleSource
    from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository

    history = InMemoryPriceHistoryRepository()
    eng = Engine(
        CONFIG,
        {"terminal": TerminalPublisher(io.StringIO())},
        InMemoryOfferRepository(),
        retry=RetryPolicy(sleep=no_sleep),
        price_history=history,
    )
    asyncio.run(run_once(ExampleSource(), eng))
    posts = [e for e in ExampleSource().script() if isinstance(e, SourcePost)]
    keys = {OfferNormalizer(MARKET_BR).normalize(p.offer).product_key for p in posts}
    assert all(history.get_product(key) is not None for key in keys)
    bug = OfferNormalizer(MARKET_BR).normalize(posts[1].offer)  # the PROMOBUG monitor
    assert history.clean_observations(bug.product_key, "BRL") == ()  # never in a baseline
    (recorded,) = history._observations[bug.product_key]  # but it was recorded, flagged
    assert recorded.exclude_from_baseline is True
    ssd = OfferNormalizer(MARKET_BR).normalize(posts[0].offer)
    (clean,) = history.clean_observations(ssd.product_key, "BRL")
    assert clean.price == ssd.price


def test_state_survives_runs_with_a_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = tmp_path / "uirasu.db"
    arguments = ["--config", str(DEFAULT_CONFIG), "--once", "--database", str(database)]
    assert main(arguments) == 0
    first = capsys.readouterr().out
    assert main(arguments) == 0
    second = capsys.readouterr().out
    logging.getLogger().handlers.clear()
    assert "== publish" in first
    assert "== publish" not in second  # the same posts are known: nothing is published twice


def test_a_restart_finishes_an_admitted_post_that_failed_to_publish(tmp_path: Path) -> None:
    from uirasu.adapters.sqlite_migrations import connect, migrate
    from uirasu.adapters.sqlite_repository import (
        SqliteDeduplicator,
        SqliteOfferRepository,
        SqlitePriceHistoryRepository,
    )

    def sqlite_engine(publisher: TerminalPublisher) -> Engine:
        connection = connect(str(tmp_path / "uirasu.db"))
        migrate(connection)
        return Engine(
            CONFIG,
            {"terminal": publisher},
            SqliteOfferRepository(connection),
            retry=RetryPolicy(sleep=no_sleep),
            price_history=SqlitePriceHistoryRepository(connection),
            dedup=SqliteDeduplicator(connection, window=timedelta(hours=6)),
        )

    first = sqlite_engine(Flaky(failures=99))
    asyncio.run(run_once(ScriptedSource(post("1", "Water Cooler 240mm ARGB")), first))
    stored = first.offers.get("example", "1")
    assert stored is not None
    assert (stored.admitted, stored.publications) == (True, ())

    after_restart = sqlite_engine(TerminalPublisher(io.StringIO()))
    asyncio.run(after_restart.handle(post("1", "Water Cooler 240mm ARGB")))
    assert after_restart.notes == ["example/1: replayed post, missing publications done"]
    done = after_restart.offers.get("example", "1")
    assert done is not None
    assert len(done.publications) == 1


def test_expired_admissions_are_pruned_as_posts_arrive(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[datetime] = []

    class Counting:
        def admit(self, offer: object) -> bool:
            return True

        def prune(self, now: datetime) -> int:
            calls.append(now)
            return 0

    monkeypatch.setattr("uirasu.app.engine._PRUNE_EVERY", 2)
    eng = Engine(
        CONFIG,
        {"terminal": TerminalPublisher(io.StringIO())},
        InMemoryOfferRepository(),
        dedup=Counting(),
        clock=lambda: T0,
    )
    for number in range(5):
        asyncio.run(eng.handle(post(str(number), f"Produto {number} teste")))
    assert calls == [T0, T0]


T_CLOCK = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


class TestCouponClock:
    """The clock task ends expired Coupons every ten minutes (ADR 0071)."""

    def test_it_asks_the_engine_on_each_tick(self, logs: io.StringIO) -> None:
        calls: list[datetime] = []
        waits: list[float] = []

        class Clocked:
            def clock(self) -> datetime:
                return T_CLOCK

            async def expire_coupons(self, now: datetime) -> int:
                calls.append(now)
                return len(calls) - 1  # nothing on the first tick, one on the second

        async def record(delay: float) -> None:
            waits.append(delay)

        asyncio.run(expire_coupons_forever(Clocked(), sleep=record, passes=2))  # type: ignore[arg-type]
        assert calls == [T_CLOCK, T_CLOCK]
        assert waits == [COUPON_CLOCK_SECONDS] == [600.0]
        assert [e["ended"] for e in entries(logs) if e["message"] == "coupons expired"] == [1]

    def test_a_failed_tick_is_logged_and_the_clock_goes_on(self, logs: io.StringIO) -> None:
        ticks = 0

        class Failing:
            def clock(self) -> datetime:
                return T_CLOCK

            async def expire_coupons(self, now: datetime) -> int:
                nonlocal ticks
                ticks += 1
                raise ConnectionError("edit failed")

        asyncio.run(expire_coupons_forever(Failing(), sleep=no_sleep, passes=2))  # type: ignore[arg-type]
        assert ticks == 2
        assert any(e["message"] == "coupon clock failed" for e in entries(logs))

    def test_the_command_line_runs_the_clock_with_the_sources_and_stops_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        events: list[str] = []

        async def fake_forever(source: object, engine: object, *, restart_delay: float) -> None:
            events.append("source")

        async def fake_clock(engine: object) -> None:
            events.append("clock")
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                events.append("clock stopped")
                raise

        monkeypatch.setattr("uirasu.app.runner.run_forever", fake_forever)
        monkeypatch.setattr("uirasu.app.runner.expire_coupons_forever", fake_clock)
        assert main(["--config", str(DEFAULT_CONFIG)]) == 0
        assert events == ["clock", "source", "clock stopped"]
        logging.getLogger().handlers.clear()

    def test_a_database_keeps_coupons_in_sqlite(self, tmp_path: Path) -> None:
        engine_with_db, _ = build_engine(DEFAULT_CONFIG, None, tmp_path / "uirasu.db")
        assert isinstance(engine_with_db.coupons, SqliteCouponRepository)


class ClosablePublisher(TerminalPublisher):
    """Records its ``close()`` and whether the event loop was still the one that used it."""

    def __init__(self, error: Exception | None = None) -> None:
        super().__init__(io.StringIO())
        self.error = error
        self.closed: list[bool] = []

    async def close(self) -> None:
        self.closed.append(asyncio.get_running_loop().is_running())
        if self.error is not None:
            raise self.error


def run_main_with(
    monkeypatch: pytest.MonkeyPatch, publisher: TerminalPublisher, *sources: object
) -> int:
    built = engine(publisher)
    monkeypatch.setattr("uirasu.app.runner.build_engine", lambda *_: (built, list(sources)))
    return main(["--config", str(DEFAULT_CONFIG), "--once"])


@pytest.mark.integration
def test_the_run_closes_its_publishers_at_the_end(monkeypatch: pytest.MonkeyPatch) -> None:
    publisher = ClosablePublisher()

    assert run_main_with(monkeypatch, publisher, ScriptedSource()) == 0
    assert publisher.closed == [True]


@pytest.mark.integration
def test_the_run_closes_its_publishers_when_a_source_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publisher = ClosablePublisher()

    with pytest.raises(ZeroDivisionError):
        run_main_with(monkeypatch, publisher, ScriptedSource(fail=ZeroDivisionError()))
    assert publisher.closed == [True]


@pytest.mark.integration
def test_a_failing_close_is_logged_and_never_hides_the_run(
    monkeypatch: pytest.MonkeyPatch, logs: io.StringIO
) -> None:
    monkeypatch.setattr("uirasu.app.runner.configure", lambda: None)
    publisher = ClosablePublisher(OSError("socket token=abc"))

    assert run_main_with(monkeypatch, publisher, ScriptedSource()) == 0
    [entry] = [e for e in entries(logs) if e["message"] == "publisher did not close"]
    assert entry["error_type"] == "OSError"
    assert "abc" not in logs.getvalue()


@pytest.mark.integration
def test_publishers_are_closed_only_after_every_source_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps: list[str] = []
    busy = asyncio.Event()

    class Slow(TerminalPublisher):
        async def publish(self, destination: Destination, message: AlertMessage) -> str:
            steps.append("publishing")
            busy.set()
            try:
                await asyncio.sleep(60)
            finally:
                steps.append("stopped")
            return "never"

        async def close(self) -> None:
            steps.append("closed")

    class FailsMeanwhile(ScriptedSource):
        async def events(self) -> AsyncIterator[SourceEvent]:
            await asyncio.wait_for(busy.wait(), timeout=5)
            raise ZeroDivisionError
            yield  # pragma: no cover

    slow = ScriptedSource(post("1", "Water Cooler 240mm ARGB"))
    with pytest.raises(ZeroDivisionError):
        run_main_with(monkeypatch, Slow(io.StringIO()), slow, FailsMeanwhile())
    assert steps[0] == "publishing"
    assert steps[-1] == "closed"
    assert steps.count("publishing") == steps.count("stopped")
