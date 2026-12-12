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
    # Second review: Unicode and parser-disagreement tricks.
    "http://\uff11\uff12\uff17.\uff10.\uff10.\uff11/",  # full-width digits
    "http://127\u30020\u30020\u30021/",  # ideographic full stops
    "http://\uff4c\uff4f\uff43\uff41\uff4c\uff48\uff4f\uff53\uff54/",  # full-width localhost
    "http://local\u200bhost/",  # zero-width space
    "http://127.0.0.1\\@example.com/",  # backslash: WHATWG reads host 127.0.0.1
    "http://example.com/\r\nX-Injected: 1",
    "http://user:pass@example.com/",
    "http://example.com:99999/",
    "http://[fec0::1]/",  # deprecated site-local
    "http://[2001:0:7f00:0001:8000:0000:f7f7:f7f7]/",  # Teredo with a loopback server
    "http://[2001:4860:4860::8888%25lo0]/",  # zone identifier
    "http://127.0.0.1./",
    "http://0x7f.0.0.1./",
    "http://2130706433./",
    # Third review: percent-encoding and characters that NFKC turns into delimiters.
    "http://127.0.0.%31/",
    "http://%31%32%37.0.0.1/",
    "http://127%2e0%2e0%2e1/",
    "http://localh%6fst/",
    "http://127.0.0.1\uff3clatest/meta-data/",  # full-width backslash
    "http://127.0.0.\uff0531/",  # full-width percent sign
    "http://example\u00a8com/",  # NFKC adds a space
    "http://0127.0.0.1/",  # octal or decimal: parsers disagree
    "http://0172.016.0.1/",
    "http://127.0.0.1../",
    "http://intranet/",  # single-label names resolve through search domains
]


@pytest.mark.sabotage
@pytest.mark.parametrize("url", BYPASS_URLS)
def test_bypass_url_is_refused(url: str) -> None:
    with pytest.raises(SsrfViolationError) as caught:
        check_url(url)
    assert caught.value.url == url  # the refusal names the URL that was asked for


@pytest.mark.sabotage
@pytest.mark.parametrize(
    "addresses",
    [
        ["93.184.216.34", "127.0.0.1"],  # one answer with a public and a loopback record
        ["fec0::1"],
        ["2001:4860:4860::8888%lo0"],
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


@pytest.mark.sabotage
@pytest.mark.parametrize(
    "location",
    ["https://A.EXAMPLE/x", "/x#again", "https://a.example:443/x", "https://a.example./x"],
)
def test_loop_variants_are_detected(location: str) -> None:
    with pytest.raises(RedirectLimitError) as caught:
        RedirectPolicy().next_hop(["https://a.example/x"], location)
    assert caught.value.loop is True
