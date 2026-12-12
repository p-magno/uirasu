"""Unit tests for the gateway's settings and SSRF-safe resolver (issue #37)."""

from __future__ import annotations

import asyncio
import socket

import pytest
from aiohttp.abc import AbstractResolver, ResolveResult

from uirasu.gateway.client import EgressHttpGateway, SsrfSafeResolver
from uirasu.ports.http_client import SsrfViolationError

PRODUCT = "Uirasu"


class FixedResolver(AbstractResolver):
    def __init__(self, *addresses: str) -> None:
        self.addresses = addresses
        self.closed = False

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        return [
            ResolveResult(hostname=host, host=a, port=port, family=family, proto=0, flags=0)
            for a in self.addresses
        ]

    async def close(self) -> None:
        self.closed = True


@pytest.mark.unit
class TestSsrfSafeResolver:
    def test_public_answers_pass_through(self) -> None:
        inner = FixedResolver("93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946")
        results = asyncio.run(SsrfSafeResolver(inner).resolve("shop.example", 443))
        assert [r["host"] for r in results] == list(inner.addresses)

    @pytest.mark.parametrize(
        "addresses", [("10.0.0.1",), ("93.184.216.34", "127.0.0.1"), ("169.254.169.254",), ()]
    )
    def test_any_internal_or_empty_answer_is_refused(self, addresses: tuple[str, ...]) -> None:
        with pytest.raises(SsrfViolationError):
            asyncio.run(SsrfSafeResolver(FixedResolver(*addresses)).resolve("shop.example"))

    def test_close_reaches_the_inner_resolver(self) -> None:
        inner = FixedResolver()
        asyncio.run(SsrfSafeResolver(inner).close())
        assert inner.closed


@pytest.mark.unit
class TestSettings:
    @pytest.mark.parametrize(
        ("options", "message"),
        [
            ({"user_agent": ""}, "user_agent"),
            ({"user_agent": "Uirasu\r\nX-Evil: 1"}, "user_agent"),
            ({"user_agent": None}, "user_agent"),
            ({"max_retries": -1}, "max_retries"),
            ({"max_retries": True}, "max_retries"),
            ({"max_timeout_seconds": 0}, "max_timeout_seconds"),
            ({"max_timeout_seconds": 121}, "max_timeout_seconds"),
            ({"max_timeout_seconds": False}, "max_timeout_seconds"),
            ({"product_token": "two words"}, "product_token"),
        ],
    )
    def test_invalid_settings(self, options: dict[str, object], message: str) -> None:
        settings: dict[str, object] = {"user_agent": "Uirasu/0.2", "product_token": PRODUCT}
        settings.update(options)
        with pytest.raises(ValueError, match=message):
            EgressHttpGateway(**settings)  # type: ignore[arg-type]

    def test_closing_twice_and_before_use_is_harmless(self) -> None:
        async def main() -> None:
            gateway = EgressHttpGateway(user_agent="Uirasu/0.2", product_token=PRODUCT)
            await gateway.close()
            await gateway.close()

        asyncio.run(main())


@pytest.mark.unit
def test_closing_an_unused_default_resolver_is_harmless() -> None:
    asyncio.run(SsrfSafeResolver().close())
