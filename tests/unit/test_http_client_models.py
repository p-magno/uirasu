"""Unit tests for the HttpRequest/HttpResponse models and typed errors (issue #34)."""

from __future__ import annotations

import pytest

from uirasu.domain.url import CanonicalUrl
from uirasu.ports.http_client import (
    EgressError,
    HttpRequest,
    HttpResponse,
    RateLimitExhaustedError,
    RedirectLimitError,
    ResponseTooLargeError,
    RobotsDisallowedError,
    SsrfViolationError,
    TransportError,
)

URL = "https://example.com/a"


def response(**changes: object) -> HttpResponse:
    base: dict[str, object] = {"status": 200, "headers": {}, "body": b"", "final_url": URL}
    base.update(changes)
    return HttpResponse(**base)  # type: ignore[arg-type]


@pytest.mark.unit
class TestHttpRequest:
    def test_defaults_and_lowercase_headers(self) -> None:
        request = HttpRequest(url=URL, headers={"User-Agent": "uirasu", "Accept": "*/*"})
        assert request.method == "GET"
        assert dict(request.headers) == {"user-agent": "uirasu", "accept": "*/*"}
        assert request.timeout_seconds == 10.0

    @pytest.mark.parametrize("method", ["POST", "PATCH"])
    def test_methods_with_body(self, method: str) -> None:
        assert HttpRequest(url=URL, method=method, body=b"{}").body == b"{}"  # type: ignore[arg-type]

    def test_tab_is_allowed_in_header_values_and_ports_in_urls(self) -> None:
        request = HttpRequest(url="https://example.com:8443/a", headers={"X-A": "a\tb"})
        assert request.headers["x-a"] == "a\tb"

    def test_headers_are_read_only(self) -> None:
        with pytest.raises(TypeError):
            HttpRequest(url=URL).headers["x"] = "y"  # type: ignore[index]

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"url": "ftp://example.com/a"}, "absolute http"),
            ({"url": "/relative"}, "absolute http"),
            ({"url": 7}, "string URL"),
            ({"method": "DELETE"}, "method must be one of"),
            ({"url": "https://example.com/a\r\nHost: evil.com"}, "control characters"),
            ({"url": "https://exa mple.com/a"}, "spaces"),
            ({"url": "https://user:pass@example.com/a"}, "credentials"),
            ({"url": "https://example.com:99999/a"}, "invalid port"),
            ({"url": "https://example.com:0/a"}, "invalid port"),
            ({"headers": {"X": "a\r\nInjected: 1"}}, "header injection"),
            ({"headers": {"X": "a\x00b"}}, "header injection"),
            ({"headers": {"": "a"}}, "invalid header name"),
            ({"headers": {"X-Foo: bar": "baz"}}, "invalid header name"),
            ({"headers": {"X Foo": "baz"}}, "invalid header name"),
            ({"headers": {"Authorization": "a", "authorization": "b"}}, "repeats the header"),
            ({"headers": {"X": 1}}, "string names to string values"),
            ({"headers": [("X", "a")]}, "mapping"),
            ({"body": "text", "method": "POST"}, "body must be bytes"),
            ({"body": b"x"}, "cannot have a body"),
            ({"timeout_seconds": 0}, "timeout_seconds"),
            ({"timeout_seconds": 121}, "timeout_seconds"),
            ({"timeout_seconds": True}, "timeout_seconds"),
            ({"timeout_seconds": float("nan")}, "timeout_seconds"),
            ({"max_body_bytes": 0}, "max_body_bytes"),
            ({"max_body_bytes": True}, "max_body_bytes"),
        ],
    )
    def test_invalid_requests(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {"url": URL}
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            HttpRequest(**base)  # type: ignore[arg-type]

    @pytest.mark.parametrize("timeout", [0.5, 120])
    def test_timeout_limits(self, timeout: float) -> None:
        assert HttpRequest(url=URL, timeout_seconds=timeout).timeout_seconds == timeout


@pytest.mark.unit
class TestHttpResponse:
    def test_ok_header_and_canonical_url(self) -> None:
        r = response(
            headers={"Content-Type": "text/html"},
            final_url="https://www.amazon.com.br/dp/B0BBWH1R8H?tag=x-20",
            redirects=["https://short.example/a"],
        )
        assert r.ok
        assert r.header("content-type") == r.header("CONTENT-TYPE") == "text/html"
        assert r.header("missing") is None
        assert r.redirects == ("https://short.example/a",)
        assert r.canonical_url == CanonicalUrl.parse("https://www.amazon.com.br/dp/B0BBWH1R8H")

    @pytest.mark.parametrize(
        ("status", "ok"), [(199, False), (200, True), (299, True), (300, False)]
    )
    def test_ok_is_2xx(self, status: int, ok: bool) -> None:
        assert response(status=status).ok is ok

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"status": 99}, "status"),
            ({"status": 600}, "status"),
            ({"status": True}, "status"),
            ({"body": "text"}, "body must be bytes"),
            ({"final_url": "not a url"}, "final_url"),
            ({"redirects": ["mailto:x@example.com"]}, "redirects"),
            ({"latency_ms": -1}, "latency_ms"),
            ({"latency_ms": "1"}, "latency_ms"),
            ({"latency_ms": True}, "latency_ms"),
            ({"latency_ms": float("nan")}, "latency_ms"),
            ({"latency_ms": float("inf")}, "latency_ms"),
            ({"headers": {"Bad Name": "x"}}, "invalid header name"),
            ({"redirects": 123}, "redirects must be a sequence"),
            ({"redirects": "https://example.com/a"}, "redirects must be a sequence"),
            ({"from_cache": "yes"}, "from_cache"),
        ],
    )
    def test_invalid_responses(self, kwargs: dict[str, object], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            response(**kwargs)

    @pytest.mark.parametrize("status", [100, 599])
    def test_status_limits(self, status: int) -> None:
        assert response(status=status).status == status


@pytest.mark.unit
class TestTypedErrors:
    @pytest.mark.parametrize(
        "error",
        [
            SsrfViolationError("x", url=URL),
            RobotsDisallowedError("x", url=URL),
            RateLimitExhaustedError("x", url=URL),
            RedirectLimitError("x", url=URL, hops=6),
            ResponseTooLargeError("x", url=URL),
            TransportError("x", url=URL),
        ],
    )
    def test_every_refusal_is_an_egress_error_with_the_url(self, error: EgressError) -> None:
        assert isinstance(error, EgressError)
        assert error.url == URL
        assert str(error) == "x"

    def test_rate_limit_retry_after(self) -> None:
        assert RateLimitExhaustedError("x", url=URL).retry_after_seconds is None
        assert RateLimitExhaustedError("x", url=URL, retry_after_seconds=0).retry_after_seconds == 0
        for bad in (-1, True, float("nan"), float("inf"), "30"):
            with pytest.raises(ValueError, match="retry_after_seconds"):
                RateLimitExhaustedError("x", url=URL, retry_after_seconds=bad)  # type: ignore[arg-type]

    def test_redirect_limit_details(self) -> None:
        error = RedirectLimitError("x", url=URL, hops=2, chain=[URL, URL], loop=True)  # type: ignore[arg-type]
        assert (error.hops, error.chain, error.loop) == (2, (URL, URL), True)
        for bad in (0, -3, True, 1.5):
            with pytest.raises(ValueError, match="hops"):
                RedirectLimitError("x", url=URL, hops=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="loop"):
            RedirectLimitError("x", url=URL, hops=1, loop="yes")  # type: ignore[arg-type]
