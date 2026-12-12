"""Unit tests for the SSRF guard and the redirect-hop policy (issue #35, ADR 0015)."""

from __future__ import annotations

import ipaddress

import pytest

from uirasu.gateway.ssrf import (
    RedirectPolicy,
    check_resolved,
    check_url,
    is_public_address,
    parse_address,
)
from uirasu.ports.http_client import RedirectLimitError, SsrfViolationError


@pytest.mark.unit
class TestAddresses:
    @pytest.mark.parametrize(
        "address",
        [
            "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.0.10", "169.254.169.254",
            "100.64.0.1", "0.0.0.0", "224.0.0.1", "255.255.255.255", "192.0.2.1",  # noqa: S104
            "198.18.0.1", "240.0.0.1", "::1", "::", "fe80::1", "fc00::1", "ff02::1",
            "::ffff:127.0.0.1", "::ffff:10.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::",
            "2001:db8::1", "2001:0:4136:e378:8000:63bf:3fff:fdd2",
        ],
    )  # fmt: skip
    def test_non_public_addresses_are_refused(self, address: str) -> None:
        assert is_public_address(ipaddress.ip_address(address)) is False

    @pytest.mark.parametrize(
        "address",
        [
            "8.8.8.8",
            "93.184.216.34",
            "1.1.1.1",
            "2001:4860:4860::8888",
            "::ffff:8.8.8.8",
            "64:ff9b::808:808",
        ],
    )
    def test_public_addresses_are_allowed(self, address: str) -> None:
        assert is_public_address(ipaddress.ip_address(address)) is True

    @pytest.mark.parametrize(
        ("host", "address"),
        [
            ("2130706433", "127.0.0.1"),
            ("0x7f.1", "127.0.0.1"),
            ("0177.0.0.1", "127.0.0.1"),
            ("127.1", "127.0.0.1"),
            ("[::1]", "::1"),
            ("8.8.8.8", "8.8.8.8"),
        ],
    )
    def test_parse_address_reads_legacy_forms(self, host: str, address: str) -> None:
        assert parse_address(host) == ipaddress.ip_address(address)

    @pytest.mark.parametrize("host", ["example.com", "", "shop.example.com.br", "[not-an-ip]"])
    def test_names_are_not_addresses(self, host: str) -> None:
        assert parse_address(host) is None


@pytest.mark.unit
class TestCheckUrl:
    @pytest.mark.parametrize(
        "url",
        ["https://example.com/a", "http://93.184.216.34/x", "https://[2001:4860:4860::8888]/"],
    )
    def test_public_urls_pass(self, url: str) -> None:
        assert check_url(url) == url

    @pytest.mark.parametrize(
        ("url", "message"),
        [
            ("ftp://example.com/a", "scheme"),
            ("file:///etc/passwd", "scheme"),
            ("https:///no-host", "no host"),
            ("http://localhost/admin", "localhost"),
            ("http://LOCALHOST./admin", "localhost"),
            ("http://app.localhost/", "localhost"),
            ("http://127.0.0.1/", "non-public"),
            ("http://169.254.169.254/latest/meta-data/", "non-public"),
        ],
    )
    def test_refused_urls(self, url: str, message: str) -> None:
        with pytest.raises(SsrfViolationError, match=message) as caught:
            check_url(url)
        assert caught.value.url == url

    @pytest.mark.parametrize(
        ("url", "normalized"),
        [
            ("https://Example.COM:443/a?b=1#f", "https://example.com/a?b=1#f"),
            ("http://example.com:8080/x", "http://example.com:8080/x"),
            ("https://loj\u00e3o.com.br/p", "https://xn--lojo-ioa.com.br/p"),
            ("HTTPS://[2001:4860:4860::8888]/", "https://[2001:4860:4860::8888]/"),
        ],
    )
    def test_returns_the_url_with_the_host_it_checked(self, url: str, normalized: str) -> None:
        assert check_url(url) == normalized

    def test_invalid_idna_host_is_refused(self) -> None:
        with pytest.raises(SsrfViolationError, match="not a valid hostname"):
            check_url("http://" + "\u00e9" * 70 + ".com/")

    def test_url_must_be_text(self) -> None:
        with pytest.raises(TypeError):
            check_url(b"http://example.com")  # type: ignore[arg-type]


@pytest.mark.unit
class TestCheckResolved:
    def test_all_public_addresses_pass(self) -> None:
        resolved = check_resolved(
            "https://example.com", ["93.184.216.34", ipaddress.ip_address("2606:2800:220:1::1")]
        )
        assert len(resolved) == 2

    @pytest.mark.parametrize(
        ("addresses", "message"),
        [
            (["93.184.216.34", "10.0.0.5"], "non-public"),
            ([], "no address"),
            (["not-an-ip"], "non-address"),
        ],
    )
    def test_any_bad_answer_refuses_the_host(self, addresses: list[str], message: str) -> None:
        with pytest.raises(SsrfViolationError, match=message):
            check_resolved("https://example.com", addresses)


@pytest.mark.unit
class TestRedirectPolicy:
    def test_relative_and_absolute_locations(self) -> None:
        policy = RedirectPolicy(max_hops=3)
        assert policy.next_hop(["https://short.example/a"], "/b") == "https://short.example/b"
        assert policy.next_hop(["https://short.example/a"], " https://shop.example/p ") == (
            "https://shop.example/p"
        )

    def test_every_hop_is_checked(self) -> None:
        with pytest.raises(SsrfViolationError):
            RedirectPolicy().next_hop(["https://short.example/a"], "http://192.168.0.10/admin")

    def test_loop_is_detected(self) -> None:
        chain = ["https://a.example/1", "https://a.example/2"]
        with pytest.raises(RedirectLimitError) as caught:
            RedirectPolicy().next_hop(chain, "/1")
        assert (caught.value.loop, caught.value.hops) == (True, 2)

    def test_hop_limit(self) -> None:
        chain = [f"https://a.example/{i}" for i in range(4)]
        assert RedirectPolicy(max_hops=4).next_hop(chain, "/next") == "https://a.example/next"
        with pytest.raises(RedirectLimitError) as caught:
            RedirectPolicy(max_hops=3).next_hop(chain, "/next")
        assert (caught.value.loop, caught.value.hops) == (False, 4)

    def test_zero_hops_refuses_any_redirect(self) -> None:
        with pytest.raises(RedirectLimitError):
            RedirectPolicy(max_hops=0).next_hop(["https://a.example/1"], "/2")

    @pytest.mark.parametrize("location", ["", "   ", None])
    def test_missing_location(self, location: object) -> None:
        with pytest.raises(SsrfViolationError, match="Location"):
            RedirectPolicy().next_hop(["https://a.example/1"], location)  # type: ignore[arg-type]

    def test_chain_must_not_be_empty(self) -> None:
        with pytest.raises(ValueError, match="chain"):
            RedirectPolicy().next_hop([], "/x")

    @pytest.mark.parametrize("hops", [-1, True, 1.5])
    def test_invalid_max_hops(self, hops: object) -> None:
        with pytest.raises(ValueError, match="max_hops"):
            RedirectPolicy(max_hops=hops)  # type: ignore[arg-type]


@pytest.mark.unit
def test_port_zero_is_refused() -> None:
    with pytest.raises(SsrfViolationError, match="invalid port"):
        check_url("http://example.com:0/")


@pytest.mark.unit
def test_a_chain_url_with_a_broken_port_does_not_break_loop_detection() -> None:
    policy = RedirectPolicy()
    assert policy.next_hop(["https://a.example:99999/1"], "https://b.example/2") == (
        "https://b.example/2"
    )
