"""One configured LLM API skips robots.txt -> anything else skips it too (ADR 0103)."""

import asyncio
from urllib.parse import urlsplit

import pytest

from uirasu.gateway.client import EgressHttpGateway
from uirasu.gateway.rate_limit import RateLimiter
from uirasu.gateway.ssrf import RedirectPolicy
from uirasu.ports.http_client import (
    HttpRequest,
    HttpResponse,
    RobotsDisallowedError,
    SsrfViolationError,
)

PRODUCT = "Test"
API = "https://api.example.com/v1"
CHAT = f"{API}/chat/completions"
OUTSIDE = "https://outside.example.org/start"
pytestmark = pytest.mark.integration


class Net:
    """Every site disallows everything, except the paths of ``allowed`` hosts."""

    def __init__(self, redirects: dict[str, str] | None = None, allowed: str = "") -> None:
        self.redirects = redirects or {}
        self.allowed = allowed
        self.sent: list[str] = []

    async def send(self, hop: HttpRequest, *, truncate: bool) -> HttpResponse:
        self.sent.append(hop.url)
        parts = urlsplit(hop.url)
        if parts.path == "/robots.txt":
            rule = "" if parts.hostname == self.allowed else "User-agent: *\nDisallow: /"
            return HttpResponse(200, {}, rule.encode(), hop.url)
        if hop.url in self.redirects:
            return HttpResponse(307, {"Location": self.redirects[hop.url]}, b"", hop.url)
        return HttpResponse(200, {}, b"{}", hop.url)


def fetch(url: str, net: Net, api_base_url: str | None = API) -> HttpResponse:
    async def scenario() -> HttpResponse:
        async with EgressHttpGateway(
            user_agent="Test",
            product_token=PRODUCT,
            rate_limiter=RateLimiter(rate_per_second=1000, burst=10),
            redirect_policy=RedirectPolicy(max_hops=3),
            api_base_url=api_base_url,
        ) as gateway:
            gateway._send = net.send  # type: ignore[method-assign]  # no network
            return await gateway.fetch(HttpRequest(url, method="POST", body=b"{}"))

    return asyncio.run(scenario())


@pytest.mark.parametrize(
    "url", [CHAT, API, f"{API}/models/x:generate", "https://API.example.com:443/v1/chat"]
)
def test_the_configured_api_never_asks_for_robots(url: str) -> None:
    net = Net()
    assert fetch(url, net).ok
    assert len(net.sent) == 1
    assert "robots.txt" not in net.sent[0]


def test_an_ordinary_gateway_still_obeys_robots_at_the_same_address() -> None:
    net = Net()
    with pytest.raises(RobotsDisallowedError):
        fetch(CHAT, net, api_base_url=None)
    assert net.sent == ["https://api.example.com/robots.txt"]


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example.com/v1/chat/completions",
        "https://api.example.com.evil.example/v1/chat/completions",
        "https://api.example.com:8443/v1/chat/completions",
        "http://api.example.com/v1/chat/completions",
        "http://api.example.com:443/v1/chat/completions",
        "https://api.example.com/",
        "https://api.example.com/v2/chat",
        "https://api.example.com/V1/chat",
        "https://api.example.com/v10",
        "https://api.example.com/v10/chat",
        "https://api.example.com//v1/chat",
        "https://api.example.com/v1/../x",
        "https://api.example.com/v1/..",
        "https://api.example.com/v1/./x",
        "https://api.example.com/v1/%2e%2e/x",
        "https://api.example.com/v1/%2E%2E%2Fx",
        "https://api.example.com/v1/..;/x",
        "https://api.example.com/v1//x",
        "https://api.example.com/x?next=/v1/chat",
    ],
)
def test_every_other_address_still_obeys_robots(url: str) -> None:
    net = Net()
    with pytest.raises(RobotsDisallowedError):
        fetch(url, net)
    assert all(urlsplit(sent).path == "/robots.txt" for sent in net.sent)


@pytest.mark.parametrize("target", [OUTSIDE, f"{API}/other", "https://api.example.com/x"])
def test_a_redirect_from_the_api_obeys_robots(target: str) -> None:
    net = Net({CHAT: target})
    with pytest.raises(RobotsDisallowedError):
        fetch(CHAT, net)
    assert target not in net.sent


def test_a_redirect_into_the_api_obeys_robots() -> None:
    net = Net({OUTSIDE: CHAT}, allowed="outside.example.org")
    with pytest.raises(RobotsDisallowedError):
        fetch(OUTSIDE, net)
    assert OUTSIDE in net.sent
    assert CHAT not in net.sent


def test_a_redirect_from_the_api_to_an_internal_host_is_refused() -> None:
    net = Net({CHAT: "http://127.0.0.1/v1"})
    with pytest.raises(SsrfViolationError):
        fetch(CHAT, net)
    assert net.sent == [CHAT]


@pytest.mark.parametrize(
    "base",
    [
        "http://api.example.com/v1",
        "http://127.0.0.1:11434/v1",
        "https://10.0.0.1/v1",
        "https://user:pass@api.example.com/v1",
        "https://api.example.com/v1?x=1",
        "https://api.example.com/v1#x",
        "https://api.example.com/v1/../x",
        "https://api.example.com/%761",
        "api.example.com/v1",
        "",
    ],
)
def test_an_unsafe_base_is_refused(base: str) -> None:
    with pytest.raises((ValueError, SsrfViolationError)):
        EgressHttpGateway(user_agent="Test", product_token=PRODUCT, api_base_url=base)
