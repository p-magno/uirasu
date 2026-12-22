"""Offline delivery and OTLP wire checks (ADR 0023)."""

import asyncio
import json
import socket
import subprocess
import sys
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from statistics import median
from threading import Thread
from time import perf_counter_ns
from unittest.mock import AsyncMock, MagicMock

import pytest
from test_two_phase_enrichment import NOW, make_engine, post

from uirasu.adapters.otel_telemetry import configured
from uirasu.app.telemetry import InMemoryTracer, NoopTelemetry, TelemetryPort, trace
from uirasu.config.enrichment import EnrichmentConfig, Price
from uirasu.domain.great_deal import SourceComment
from uirasu.enrichment.dispatcher import Dispatcher
from uirasu.enrichment.openai_compatible import OpenAICompatible
from uirasu.ports.http_client import HttpRequest, HttpResponse
from uirasu.ports.source import NewComments

pytestmark = pytest.mark.integration
BASE = "OTEL_EXPORTER_OTLP_ENDPOINT"
END = "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    for key in list(os.environ):
        if key.startswith("OTEL_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")


def test_optional() -> None:
    with configured() as tracer:
        assert isinstance(tracer, NoopTelemetry)
    code = """
import sys,os
sys.modules["opentelemetry"]=None
import uirasu, uirasu.app.runner, uirasu.app.model_router
import uirasu.enrichment.openai_compatible, uirasu.enrichment.dispatcher
from uirasu.adapters.otel_telemetry import configured
os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"]="http://127.0.0.1:1"
with configured():
    pass
"""
    result = subprocess.run(  # noqa: S603 - fixed interpreter and script
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert "uirasu[observability]" in result.stderr


@pytest.mark.parametrize("point", ["open", "set", "close"])
def test_broken(point: str, caplog: pytest.LogCaptureFixture) -> None:
    engine, publisher = make_engine(None)
    engine.telemetry = MagicMock()
    scope = engine.telemetry.span.return_value
    target = {
        "open": scope.__enter__,
        "set": scope.__enter__.return_value.set,
        "close": scope.__exit__,
    }[point]
    target.side_effect = RuntimeError("sensitive")
    asyncio.run(engine.handle(post(1)))
    publisher.publish.assert_awaited_once()
    assert caplog.text.count("Tracing failed") == 1
    assert "sensitive" not in caplog.text


def test_pause() -> None:
    async def run() -> None:
        client = AsyncMock()
        client.fetch.return_value = HttpResponse(429, {}, b"", "https://example.org")
        settings = EnrichmentConfig()
        tracer = InMemoryTracer()
        async with Dispatcher(OpenAICompatible(client, settings, ()), settings) as dispatcher:
            engine, publisher = make_engine(dispatcher)
            engine.telemetry = tracer
            await engine.handle(post(1))
            await engine.handle(post(2))
        assert publisher.publish.await_count == 2
        parents = [s for s in tracer.spans if s.name == "offer"]
        children = [s for s in tracer.spans if s.name == "enrich"]
        assert [s.parent for s in children] == [s.ref for s in parents]
        assert all(s.attributes["paused"] for s in children)
        [llm] = [s for s in tracer.spans if s.name == "llm"]
        assert llm.parent == children[0].ref
        assert "cost_usd" not in llm.attributes

    asyncio.run(run())


async def _wire_offer(tracer: TelemetryPort) -> None:
    client = AsyncMock()
    client.fetch.return_value = HttpResponse(
        200,
        {},
        (
            b'{"choices":[],"usage":{"prompt_tokens":500,'
            b'"completion_tokens":500},"model":"sensitive"}'
        ),
        "https://example.org",
    )
    config = EnrichmentConfig(
        model="Bearer sensitive", prices={"Bearer sensitive": Price(input="1", output="3")}
    )
    async with Dispatcher(OpenAICompatible(client, config, ()), config) as dispatcher:
        engine, publisher = make_engine(dispatcher)
        engine.telemetry = tracer
        await engine.handle(post(1))
        publisher.publish.assert_awaited_once()


def test_wire(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("opentelemetry.exporter.otlp.proto.http.trace_exporter")
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
    from opentelemetry.trace import get_tracer_provider

    original = get_tracer_provider()
    packets = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            packets.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setenv(BASE, f"http://127.0.0.1:{server.server_port}")
        monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "host.name=sensitive")
        try:
            with configured() as tracer:
                asyncio.run(_wire_offer(tracer))
                with pytest.raises(ValueError, match="sensitive"), trace("tfidf", telemetry=tracer):
                    raise ValueError("sensitive")
        finally:
            server.shutdown()
            thread.join()
    assert get_tracer_provider() is original
    spans = {}
    for path, packet in packets:
        assert path == "/v1/traces"
        assert b"sensitive" not in packet
        assert b"Nebula" not in packet
        for resource in ExportTraceServiceRequest.FromString(packet).resource_spans:
            assert {a.key for a in resource.resource.attributes} == {
                "service.name",
                "service.version",
            }
            spans.update({s.name: s for scope in resource.scope_spans for s in scope.spans})
    assert set(spans) == {"offer", "normalize", "classify", "publish", "llm", "enrich", "tfidf"}
    assert spans["publish"].parent_span_id == spans["offer"].span_id
    assert {a.key: a.value.double_value for a in spans["llm"].attributes}["cost_usd"] == 0.002
    assert spans["enrich"].parent_span_id == spans["offer"].span_id
    assert spans["llm"].parent_span_id == spans["enrich"].span_id
    assert not spans["tfidf"].events
    assert not spans["llm"].events
    assert {a.key: a.value.string_value for a in spans["llm"].attributes}["model"] == "[redacted]"


def test_interleaved(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("opentelemetry.exporter.otlp.proto.http.trace_exporter")

    async def run() -> None:
        with socket.socket() as offline:
            offline.bind(("127.0.0.1", 0))
            monkeypatch.setenv(END, f"http://127.0.0.1:{offline.getsockname()[1]}/v1/traces")
            with configured() as otel:
                assert not isinstance(otel, NoopTelemetry)
                cases = []
                for tracer in (NoopTelemetry(), InMemoryTracer(), otel):
                    engine, publisher = make_engine(None)
                    engine.telemetry = tracer
                    cases.append((engine, publisher, []))
                for i in range(201):
                    event = post(i)
                    for engine, _, samples in cases:
                        start = perf_counter_ns()
                        await engine.handle(event)
                        samples.append((perf_counter_ns() - start) / 1e6)
                    cases.append(cases.pop(0))
                for engine, publisher, samples in cases:
                    assert publisher.publish.await_count == 201
                    assert publisher.publish.await_args_list == cases[0][1].publish.await_args_list
                    print(type(engine.telemetry).__name__, median(samples), "ms")

    asyncio.run(run())


@pytest.mark.parametrize("error", [ImportError, ValueError])
def test_init_failure(monkeypatch: pytest.MonkeyPatch, error: type[Exception]) -> None:
    monkeypatch.setenv(BASE, "http://127.0.0.1:1")
    monkeypatch.setattr("uirasu.adapters.otel_telemetry._provider", MagicMock(side_effect=error))
    with configured() as tracer:
        assert isinstance(tracer, NoopTelemetry)


def test_shutdown_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(BASE, "http://127.0.0.1:1")
    provider = MagicMock()
    provider.shutdown.side_effect = ValueError("sensitive")
    monkeypatch.setattr("uirasu.adapters.otel_telemetry._provider", lambda endpoint: provider)
    with pytest.raises(RuntimeError, match="original"), configured():
        raise RuntimeError("original")
    assert "shutdown failed" in caplog.text
    assert "sensitive" not in caplog.text


def test_first_publication_from_comments() -> None:
    async def run() -> None:
        tracer = InMemoryTracer()
        client = AsyncMock()
        client.fetch.return_value = HttpResponse(
            200,
            {},
            json.dumps(
                {
                    "choices": [
                        {"message": {"content": '{"niche":null,"confidence":null,"summary":null}'}}
                    ],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2},
                }
            ).encode(),
            "https://example.org",
        )
        config = EnrichmentConfig(prices={"local-model": Price(input="1", output="2")})
        async with Dispatcher(OpenAICompatible(client, config, ()), config) as dispatcher:
            engine, publisher = make_engine(dispatcher)
            engine.telemetry = tracer
            event = post(1)
            await engine.handle(replace(event, offer=replace(event.offer, title="Lunar Orbit")))
            publisher.publish.assert_not_awaited()
            initial = len(tracer.spans)
            for text in ("comprei", "peguei"):
                await engine.handle(NewComments("example", "1", NOW, (SourceComment(NOW, text),)))
        publisher.publish.assert_awaited_once()
        client.fetch.assert_awaited_once()
        assert [s.name for s in tracer.spans[initial:]] == ["offer", "publish", "enrich", "llm"]
        root, publish, enrich, llm = tracer.spans[initial:]
        assert publish.parent == enrich.parent == root.ref
        assert llm.parent == enrich.ref
        assert llm.attributes["cost_usd"] > 0

    asyncio.run(run())


def test_pause_marks_cancelled_peer() -> None:
    async def run() -> None:
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def fetch(request: HttpRequest) -> HttpResponse:
            if not started.is_set():
                started.set()
                try:
                    await asyncio.Future()
                finally:
                    cancelled.set()
            return HttpResponse(429, {}, b"", "https://example.org")

        client = AsyncMock()
        client.fetch.side_effect = fetch
        tracer = InMemoryTracer()
        config = EnrichmentConfig(concurrency=2)
        async with Dispatcher(OpenAICompatible(client, config, ()), config) as dispatcher:
            engine, _ = make_engine(dispatcher)
            engine.telemetry = tracer
            await engine.handle(post(1))
            await started.wait()
            await engine.handle(post(2))
        assert cancelled.is_set()
        assert [s.attributes.get("paused") for s in tracer.spans if s.name == "enrich"] == [
            True,
            True,
        ]

    asyncio.run(run())


@pytest.mark.parametrize("point", ["open", "set", "close"])
@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit])
def test_process_exit_propagates(point: str, stop: type[BaseException]) -> None:
    tracer = MagicMock()
    scope = tracer.span.return_value
    target = {
        "open": scope.__enter__,
        "set": scope.__enter__.return_value.set,
        "close": scope.__exit__,
    }[point]
    target.side_effect = stop()
    with pytest.raises(stop), trace("publish", telemetry=tracer):
        pass
