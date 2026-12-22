"""Exact origin -> any private host; validated summary -> invented number (ADR 0020)."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from uirasu.enrichment.guard import safe_summary
from uirasu.gateway.client import EgressHttpGateway
from uirasu.ports.http_client import HttpRequest, HttpResponse, SsrfViolationError

PRODUCT = "Test"
pytestmark = pytest.mark.sabotage
LOCAL = "http://127.0.0.1:11434/v1"


def test_local_scope() -> None:
    async def scenario() -> None:
        async with EgressHttpGateway(user_agent="Test", product_token=PRODUCT) as ordinary:
            with pytest.raises(SsrfViolationError):
                await ordinary.fetch(HttpRequest(LOCAL))
        async with EgressHttpGateway(
            user_agent="Test", product_token=PRODUCT, loopback_base_url=LOCAL
        ) as gateway:
            for host in [
                "127.0.0.2",
                "localhost",
                "[::1]",
                "10.0.0.1",
                "192.168.1.1",
                "169.254.169.254",
            ]:
                with pytest.raises(SsrfViolationError):
                    await gateway.fetch(HttpRequest(LOCAL.replace("127.0.0.1", host)))
            for target in [LOCAL.replace("11434", "123"), LOCAL.replace("http", "https")]:
                with pytest.raises(SsrfViolationError):
                    await gateway.fetch(HttpRequest(target))
            remote = "https://remote.example/"
            gateway._send = AsyncMock(
                side_effect=[
                    HttpResponse(404, {}, b"", remote),
                    HttpResponse(307, {"Location": LOCAL}, b"", remote),
                ]
            )
            with pytest.raises(SsrfViolationError):
                await gateway.fetch(HttpRequest(remote))

    asyncio.run(scenario())


def test_invented_discount() -> None:
    assert safe_summary("50% off", "Nebula 500", "150.00") is None
