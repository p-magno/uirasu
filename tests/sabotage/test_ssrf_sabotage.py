"""Sabotage tests: hand-crafted attempts to reach internal addresses through the guard (#35).

Each case is a known SSRF bypass trick; every one must be refused.
"""

from __future__ import annotations

import pytest

from uirasu.gateway.ssrf import RedirectPolicy, check_resolved, check_url
from uirasu.ports.http_client import RedirectLimitError, SsrfViolationError

BYPASS_URLS = [
    "http://127.0.0.1/",
    "http://127.1/",
    "http://0177.0.0.1/",
    "http://0x7f000001/",
    "http://0x7f.0x0.0x0.0x1/",
    "http://2130706433/",
    "http://017700000001/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "http://[::ffff:7f00:1]/",
    "http://[0:0:0:0:0:ffff:127.0.0.1]/",
    "http://[64:ff9b::127.0.0.1]/",
    "http://[2002:7f00:1::]/",
    "http://0.0.0.0/",
    "http://0/",
    "http://localhost/",
    "http://LocalHost./",
    "http://admin.localhost/",
    "http://169.254.169.254/latest/meta-data/",
    "http://[fe80::1%25eth0]/",
    "http://10.0.0.1:8080/",
    "http://192.168.1.1/",
    "http://100.100.100.200/",
    "http://user@127.0.0.1/",
    "gopher://example.com/",
    "file:///etc/passwd",
]


@pytest.mark.sabotage
@pytest.mark.parametrize("url", BYPASS_URLS)
def test_bypass_url_is_refused(url: str) -> None:
    with pytest.raises(SsrfViolationError):
        check_url(url)


@pytest.mark.sabotage
@pytest.mark.parametrize(
    "addresses",
    [
        ["93.184.216.34", "127.0.0.1"],  # DNS answer mixing public and loopback (rebinding)
        ["::ffff:10.0.0.1"],
        ["0.0.0.0"],  # noqa: S104 - an address the guard must refuse, not a bind
    ],
)
def test_resolution_to_any_internal_address_is_refused(addresses: list[str]) -> None:
    with pytest.raises(SsrfViolationError):
        check_resolved("https://rebind.example", addresses)


@pytest.mark.sabotage
def test_public_redirect_to_internal_hop_is_refused() -> None:
    with pytest.raises(SsrfViolationError):
        RedirectPolicy().next_hop(
            ["https://public.example/start"], "http://[::ffff:169.254.169.254]/"
        )


@pytest.mark.sabotage
def test_redirect_ping_pong_is_a_loop() -> None:
    with pytest.raises(RedirectLimitError):
        RedirectPolicy().next_hop(
            ["https://a.example/x", "https://b.example/y"], "https://a.example/x"
        )
