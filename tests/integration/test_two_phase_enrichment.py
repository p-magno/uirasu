"""Offline Phase 1 latency and Phase 2 delivery (ADRs 0008, 0036)."""

import asyncio
import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import AsyncMock

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.app.engine import Engine
from uirasu.app.runner import main
from uirasu.config.enrichment import EnrichmentConfig
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.offer import RawOffer
from uirasu.enrichment.dispatcher import Dispatcher
from uirasu.enrichment.openai_compatible import OpenAICompatible
from uirasu.ports.enricher import Enrichment, EnrichmentError, ProviderLimitError
from uirasu.ports.http_client import HttpResponse
from uirasu.ports.source import SourcePost

pytestmark = pytest.mark.integration
NOW = datetime(2026, 1, 1, tzinfo=UTC)
CONFIG = load_config(DEFAULT_CONFIG)


def post(i: int) -> SourcePost:
    raw = RawOffer(
        title=f"Water Cooler Nebula {i}mm",
        price="131,27",
        source="example",
        observed_at=NOW,
        url=f"https://www.kabum.com.br/produto/{910000 + i}/nebula",
        store="kabum",
    )
    return SourcePost("example", str(i), NOW, raw)


def make_engine(dispatcher: Dispatcher | None) -> tuple[Engine, AsyncMock]:
    publisher = AsyncMock()
    publisher.publish.return_value = "receipt"
    return Engine(
        CONFIG,
        {"terminal": publisher},
        InMemoryOfferRepository(),
        dispatcher=dispatcher,
        clock=lambda: NOW,
    ), publisher


@pytest.mark.parametrize("enabled", [False, True])
def test_publish_before_slow_provider(enabled: bool) -> None:
    async def scenario() -> None:
        release = asyncio.Event()
        started = asyncio.Event()

        async def delayed(*args: object) -> Enrichment:
            started.set()
            await release.wait()
            return Enrichment(summary="Nebula", niche="other")

        llm = AsyncMock()
        llm.enrich.side_effect = delayed
        async with Dispatcher(llm, EnrichmentConfig(queue_size=64, concurrency=2)) as dispatcher:
            engine, publisher = make_engine(dispatcher if enabled else None)
            timings = []
            for i in range(31):
                event = post(i)
                start = perf_counter()
                await engine.handle(event)
                timings.append((perf_counter() - start) * 1000)
                await asyncio.sleep(0)
            print(f"{enabled=} median_ms={median(timings):.4f}")
            assert median(timings) < 5
            assert publisher.publish.await_count == 31
            assert started.is_set() == enabled
            assert llm.enrich.await_count == (2 if enabled else 0)
            publisher.edit.assert_not_awaited()
            await engine.handle(post(0))
            release.set()
        assert llm.enrich.await_count == (31 if enabled else 0)
        if enabled:
            assert publisher.edit.await_count == 31
            original = publisher.publish.await_args_list[0].args[1]
            receipt, edited = publisher.edit.await_args_list[0].args
            assert receipt == "receipt"
            assert (edited.title, edited.price, edited.link, edited.niche) == (
                original.title,
                original.price,
                original.link,
                original.niche,
            )
            assert "Nebula" in edited.details

    asyncio.run(asyncio.wait_for(scenario(), 3))


@pytest.mark.parametrize(
    "case", ["failure", "timeout", "garbage", "limit", "empty", "edit", "ended"]
)
def test_phase_two_isolated(case: str, caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        settings = EnrichmentConfig(timeout_seconds=0.02, concurrency=1)
        llm = AsyncMock()
        release = asyncio.Event()

        async def delayed(*args: object) -> Enrichment:
            await release.wait()
            return Enrichment(summary="Nebula")

        llm.enrich.return_value = Enrichment(summary="Nebula")
        if case == "failure":
            llm.enrich.side_effect = EnrichmentError()
        if case == "limit":
            llm.enrich.side_effect = ProviderLimitError(75)
        if case in {"timeout", "ended"}:
            llm.enrich.side_effect = delayed
        if case == "empty":
            llm.enrich.return_value = Enrichment()
        if case == "garbage":
            http = AsyncMock()
            http.fetch.return_value = HttpResponse(200, {}, b"PRIVATE", "https://api.example/")
            llm = OpenAICompatible(http, settings, ())
        async with Dispatcher(llm, settings) as dispatcher:
            engine, publisher = make_engine(dispatcher)
            if case == "edit":
                publisher.edit.side_effect = ValueError()
            await engine.handle(post(0))
            if case == "limit":
                await engine.handle(post(1))
            if case == "ended":
                await asyncio.sleep(0)
                await engine.add_details("example", "0", ended=True)
                release.set()
        assert publisher.publish.await_count >= 1
        assert publisher.edit.await_count == int(case in {"ended", "edit"})
        if case == "limit":
            llm.enrich.assert_awaited_once()
        if case not in {"empty", "ended"}:
            assert any(r.levelno >= logging.WARNING for r in caplog.records)
        assert "PRIVATE" not in caplog.text

    asyncio.run(asyncio.wait_for(scenario(), 2))


def test_queue_overflow_and_cancellation(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        llm = AsyncMock()
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def delayed(*args: object) -> Enrichment:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
            return Enrichment()

        llm.enrich.side_effect = delayed
        settings = EnrichmentConfig(queue_size=1)

        async def interrupted() -> None:
            async with Dispatcher(llm, settings) as dispatcher:
                engine, publisher = make_engine(dispatcher)
                await engine.handle(post(1))
                await started.wait()
                await engine.handle(post(2))
                await engine.handle(post(3))
                assert "queue full" in caplog.text
                assert publisher.publish.await_count == 3
                raise RuntimeError("stop")

        with pytest.raises(RuntimeError, match="stop"):
            await interrupted()
        assert stopped.is_set()
        llm.enrich.assert_awaited_once()

    asyncio.run(asyncio.wait_for(scenario(), 2))


def test_end_waits_for_edit_in_progress() -> None:
    async def scenario() -> None:
        llm = AsyncMock()
        llm.enrich.return_value = Enrichment(summary="Nebula")
        editing = asyncio.Event()
        release = asyncio.Event()

        async def edit(*args: object) -> None:
            editing.set()
            await release.wait()

        async with Dispatcher(llm, EnrichmentConfig()) as dispatcher:
            engine, publisher = make_engine(dispatcher)
            publisher.edit.side_effect = edit
            await engine.handle(post(1))
            await editing.wait()
            ending = asyncio.create_task(engine.add_details("example", "1", ended=True))
            await asyncio.sleep(0)
            assert publisher.edit.await_count == 1
            release.set()
            assert await ending == 1
            assert "Nebula" not in publisher.edit.await_args.args[1].details

    asyncio.run(asyncio.wait_for(scenario(), 2))


def test_cli_drains_before_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shutil.copytree(DEFAULT_CONFIG, tmp_path / "rules")
    (tmp_path / "rules" / "enrichment.toml").write_text("enabled=true")
    enrich = AsyncMock(return_value=Enrichment(summary="Nebula"))
    monkeypatch.setattr(OpenAICompatible, "enrich", enrich)
    assert main(["--config", str(tmp_path / "rules"), "--once"]) == 0
    assert enrich.await_count > 0
