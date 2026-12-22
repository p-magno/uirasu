"""Offline Phase 1 latency and Phase 2 delivery (ADRs 0008, 0036)."""

import asyncio
import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any
from unittest.mock import AsyncMock

import pytest

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.app.engine import Engine
from uirasu.app.runner import main
from uirasu.config.enrichment import EnrichmentConfig
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import Offer, RawOffer
from uirasu.enrichment.dispatcher import Dispatcher
from uirasu.enrichment.openai_compatible import OpenAICompatible
from uirasu.gateway.client import EgressHttpGateway
from uirasu.ports.enricher import Enrichment, EnrichmentError, ProviderLimitError
from uirasu.ports.http_client import HttpResponse
from uirasu.ports.source import NewComments, SourcePost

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


@pytest.mark.parametrize("restarted", [False, True])
def test_later_publication_never_revives_an_ended_post(restarted: bool) -> None:
    async def scenario() -> None:
        llm = AsyncMock()
        llm.enrich.return_value = Enrichment(summary="Nebula")
        bought = tuple(SourceComment(NOW, text) for text in ("comprei", "peguei"))
        async with Dispatcher(llm, EnrichmentConfig()) as first:
            engine, publisher = make_engine(first)
            await engine.handle(post(1))
        assert publisher.edit.await_count == 1
        async with Dispatcher(llm, EnrichmentConfig()) as second:
            # A restart forgets which posts ended: the stored publications must decide.
            engine.dispatcher = None if restarted else second
            await engine.add_details("example", "1", ended=True)
            engine.dispatcher = second
            await engine.handle(NewComments("example", "1", NOW, bought))
        assert publisher.publish.await_count == 2
        assert llm.enrich.await_count == 1
        assert publisher.edit.await_count == 2

    asyncio.run(asyncio.wait_for(scenario(), 2))


def test_end_during_the_first_publication_prevents_enrichment() -> None:
    async def scenario() -> None:
        llm = AsyncMock()
        llm.enrich.return_value = Enrichment(summary="Nebula")
        publishing = asyncio.Event()
        release = asyncio.Event()

        async def publish(*args: object) -> str:
            publishing.set()
            await release.wait()
            return "receipt"

        async with Dispatcher(llm, EnrichmentConfig()) as dispatcher:
            engine, publisher = make_engine(dispatcher)
            publisher.publish.side_effect = publish
            handling = asyncio.create_task(engine.handle(post(1)))
            await publishing.wait()
            await engine.add_details("example", "1", ended=True)
            release.set()
            await handling
            await engine.handle(post(2))  # other posts are still enriched
        assert [call.args[0].title for call in llm.enrich.await_args_list] == [
            "Water Cooler Nebula 2mm"
        ]

    asyncio.run(asyncio.wait_for(scenario(), 2))


def test_remembered_ends_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        monkeypatch.setattr("uirasu.enrichment.dispatcher.MAX_ENDED", 2)
        dispatcher = Dispatcher(AsyncMock(), EnrichmentConfig())
        for post_id in ("1", "2", "1", "3"):
            await dispatcher.invalidate("example", post_id)
        assert list(dispatcher._ended) == [("example", "1"), ("example", "3")]

    asyncio.run(scenario())


def test_limit_cancels_calls_but_not_a_started_edit(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        editing = asyncio.Event()
        limited = asyncio.Event()
        cancelled = []

        async def enrich(offer: Offer) -> Enrichment:
            if "Nebula 1mm" in offer.title:
                return Enrichment(summary="Nebula")
            if "Nebula 2mm" in offer.title:
                await editing.wait()
                await asyncio.sleep(0.01)
                limited.set()
                raise ProviderLimitError(30)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.append(offer.title)
                raise
            return Enrichment()

        async def edit(*args: object) -> None:
            editing.set()
            await limited.wait()
            await asyncio.sleep(0.01)

        llm = AsyncMock()
        llm.enrich.side_effect = enrich
        async with Dispatcher(llm, EnrichmentConfig(concurrency=3)) as dispatcher:
            engine, publisher = make_engine(dispatcher)
            publisher.edit.side_effect = edit
            for i in range(1, 5):
                await engine.handle(post(i))
        assert publisher.edit.await_count == 1
        assert cancelled == ["Water Cooler Nebula 3mm"]
        assert llm.enrich.await_count == 3
        assert "1 calls in progress dropped" in caplog.text
        assert "edit failed" not in caplog.text

    asyncio.run(asyncio.wait_for(scenario(), 2))


@pytest.mark.parametrize("failing", [False, True])
def test_shutdown_logs_what_it_drops(failing: bool, caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        llm = AsyncMock()
        started = asyncio.Event()

        async def endless(*args: object) -> Enrichment:
            started.set()
            await asyncio.Event().wait()
            return Enrichment()

        llm.enrich.side_effect = endless
        dispatcher = Dispatcher(llm, EnrichmentConfig(timeout_seconds=30))
        dispatcher._drain_seconds = 0.01

        async def run() -> None:
            async with dispatcher:
                engine, _ = make_engine(dispatcher)
                for i in range(3):
                    await engine.handle(post(i))
                await started.wait()
                if failing:
                    raise RuntimeError("stop")

        if failing:
            with pytest.raises(RuntimeError, match="stop"):
                await run()
        else:
            await run()
        assert "enrichment stopped: 2 queued offers dropped, 1 in progress cancelled" in caplog.text

    asyncio.run(asyncio.wait_for(scenario(), 2))


def test_cli_drains_before_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shutil.copytree(DEFAULT_CONFIG, tmp_path / "rules")
    (tmp_path / "rules" / "enrichment.toml").write_text("enabled=true")
    enrich = AsyncMock(return_value=Enrichment(summary="Nebula"))
    monkeypatch.setattr(OpenAICompatible, "enrich", enrich)
    options = []
    create = EgressHttpGateway.__init__

    def spy(self: EgressHttpGateway, **kwargs: Any) -> None:
        options.append((kwargs.get("api_base_url"), kwargs.get("loopback_base_url")))
        create(self, **kwargs)

    monkeypatch.setattr(EgressHttpGateway, "__init__", spy)
    assert main(["--config", str(tmp_path / "rules"), "--once"]) == 0
    assert enrich.await_count > 0
    base = EnrichmentConfig().base_url
    assert options == [(base, base)]  # the only gateway exempt from robots.txt (ADR 0103)


def test_phase_one_publishes_at_cap(caplog: pytest.LogCaptureFixture) -> None:
    from decimal import Decimal
    from unittest.mock import Mock

    from uirasu.adapters.memory_enrichment import MemoryEnrichment
    from uirasu.app.model_router import ModelRouter

    config = EnrichmentConfig.model_validate(
        {"budget": {"daily_usd": "1"}, "prices": {"local-model": {"input": "1", "output": "2"}}}
    )
    store = MemoryEnrichment()
    assert store.reserve(NOW.date().isoformat(), Decimal(1), Decimal(1))
    provider = Mock(input_bound=Mock(return_value=10), enrich=AsyncMock())
    router = ModelRouter(config, (), provider, store, store, clock=lambda: NOW)

    async def run() -> None:
        async with Dispatcher(router, config) as dispatcher:
            engine, publisher = make_engine(dispatcher)
            await engine.handle(post(1))
            await engine.handle(post(2))
        assert publisher.publish.await_count == 2
        publisher.edit.assert_not_awaited()
        provider.enrich.assert_not_awaited()
        assert caplog.text.count("Daily enrichment budget insufficient") == 1

    asyncio.run(run())
