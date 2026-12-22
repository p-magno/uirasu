"""Per-request measurements and privacy (ADR 0023)."""

import asyncio
import json
from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import pytest

from test_router_cache import OFFER, router
from uirasu.app.telemetry import InMemoryTracer, trace
from uirasu.config.enrichment import EnrichmentConfig, Price
from uirasu.enrichment.openai_compatible import OpenAICompatible
from uirasu.ports.enricher import EnrichmentError, ProviderLimitError
from uirasu.ports.http_client import HttpResponse

pytestmark = pytest.mark.unit
SECRET = "sk-" + "x" * 24


@pytest.mark.parametrize(
    ("status", "content"), [(200, "valid"), (200, "broken"), (200, "empty"), (429, "valid")]
)
@pytest.mark.parametrize("priced", [True, False])
def test_records_span_with_tokens_latency_and_cost(status: int, content: str, priced: bool) -> None:
    config = EnrichmentConfig(
        model="orbit", prices={"orbit": Price(input="1.23", output="4")} if priced else {}
    )
    data = {"usage": {"prompt_tokens": 7, "completion_tokens": 3}, "choices": []}
    if content != "empty":
        body = (
            json.dumps(dict(niche=None, confidence=None, summary=None))
            if content == "valid"
            else "!"
        )
        data["choices"] = [{"message": {"content": body}}]
    client = AsyncMock()
    client.fetch.return_value = HttpResponse(
        status, {}, json.dumps(data).encode(), "https://example.org"
    )
    tracer = InMemoryTracer()
    with trace("enrich", telemetry=tracer):
        call = OpenAICompatible(client, config, ()).enrich(OFFER)
        if status == 429 or content != "valid":
            with pytest.raises(ProviderLimitError if status == 429 else EnrichmentError):
                asyncio.run(call)
        else:
            asyncio.run(call)
    [span] = [s for s in tracer.spans if s.name == "llm"]
    a = span.attributes
    assert a["model"] == "orbit"
    assert a["latency_ms"] >= 0
    assert a["schema_error"] is (content != "valid")
    if status == 429:
        assert "input_tokens" not in a
    else:
        assert (a["input_tokens"], a["output_tokens"]) == (7, 3)
    if priced and status == 200:
        assert a["cost_usd"] == Decimal("0.00002061")
    else:
        assert "cost_usd" not in a


def test_redacts_secrets_from_trace_attributes() -> None:
    tracer = InMemoryTracer()
    with trace("llm", telemetry=tracer, model=SECRET, title="Orbit") as span:
        assert tracer.spans[0].attributes == {"model": "[redacted]"}
        span.set(model="Bearer abc", chat_id=42, url="https://example.org")
    assert tracer.spans[0].attributes.keys() == {"model", "latency_ms"}
    assert tracer.spans[0].attributes["model"] == "[redacted]"


@pytest.mark.parametrize("error", [ValueError(SECRET), asyncio.CancelledError(SECRET)])
def test_propagates(error: BaseException) -> None:
    tracer = InMemoryTracer()
    with pytest.raises(type(error)) as caught, trace("offer", telemetry=tracer):
        raise error
    assert caught.value is error
    assert tracer.spans[0].attributes == {"error_type": type(error).__name__}


def test_local_cache_and_budget() -> None:
    r = router()
    r.classifier = Mock(predict=Mock(return_value=Mock(label="space", confidence=0.98)))
    tracer = InMemoryTracer()
    for _ in range(2):
        with trace("enrich", telemetry=tracer):
            asyncio.run(r.enrich(OFFER))
    assert [s.name for s in tracer.spans] == ["enrich", "tfidf", "enrich"]
    assert tracer.spans[1].attributes["confidence"] == 0.98
    assert tracer.spans[1].attributes["latency_ms"] >= 0
    assert tracer.spans[-1].attributes["cache_hit"]
    price = {"input": "1", "output": "1"}
    r = router(budget={"daily_usd": "0.000001"}, prices={"local-model": price, "next": price})
    with trace("enrich", telemetry=tracer):
        asyncio.run(r.enrich(OFFER))
    assert tracer.spans[-1].attributes == {"budget_exhausted": True}


def test_unknown_span_dropped() -> None:
    tracer = InMemoryTracer()
    with trace("secret", telemetry=tracer) as span:
        span.set(model="orbit")
    assert tracer.spans == []


def test_missing_key_never_starts_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SYNTHETIC_KEY", raising=False)
    tracer = InMemoryTracer()
    client = AsyncMock()
    adapter = OpenAICompatible(client, EnrichmentConfig(key_env="SYNTHETIC_KEY"), ())
    with pytest.raises(EnrichmentError), trace("enrich", telemetry=tracer):
        asyncio.run(adapter.enrich(OFFER))
    client.fetch.assert_not_awaited()
    assert [s.name for s in tracer.spans] == ["enrich"]
