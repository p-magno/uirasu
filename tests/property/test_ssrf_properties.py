"""Property tests: no address inside a non-public range ever passes the SSRF guard (issue #35)."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.gateway.ssrf import check_url, is_public_address
from uirasu.ports.http_client import SsrfViolationError

BLOCKED_V4 = [
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24",
    "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4",
]  # fmt: skip
BLOCKED_V6 = [
    "::1/128",
    "::/128",
    "fc00::/7",
    "fe80::/10",
    "fec0::/10",
    "ff00::/8",
    "2001:db8::/32",
]


def _address_in(network: str) -> st.SearchStrategy[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    net = ipaddress.ip_network(network)
    first, last = int(net.network_address), int(net.broadcast_address)
    return st.integers(first, last).map(
        lambda n: ipaddress.ip_address(n) if net.version == 4 else ipaddress.IPv6Address(n)
    )


# IANA marks 192.0.0.9 (PCP anycast) and 192.0.0.10 (TURN anycast) as globally reachable, so the
# guard rightly allows them even though the rest of 192.0.0.0/24 is special-purpose.
_GLOBAL_EXCEPTIONS = frozenset(
    {ipaddress.ip_address("192.0.0.9"), ipaddress.ip_address("192.0.0.10")}
)
_BLOCKED = st.one_of(*(_address_in(n) for n in BLOCKED_V4 + BLOCKED_V6)).filter(
    lambda a: a not in _GLOBAL_EXCEPTIONS
)
_BLOCKED_V4 = st.one_of(*(_address_in(n) for n in BLOCKED_V4)).filter(
    lambda a: a not in _GLOBAL_EXCEPTIONS
)


@pytest.mark.property
@given(_BLOCKED)
def test_every_address_in_a_blocked_range_is_refused(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> None:
    assert not is_public_address(address)


_PUBLIC_SERVER = int(ipaddress.IPv4Address("8.8.8.8"))
_PUBLIC_CLIENT = ~int(ipaddress.IPv4Address("1.1.1.1")) & 0xFFFFFFFF


@pytest.mark.property
@given(_BLOCKED_V4)
def test_ipv6_forms_that_embed_a_blocked_ipv4_are_refused(address: ipaddress.IPv4Address) -> None:
    n = int(address)
    for embedded in (
        ipaddress.IPv6Address((0xFFFF << 32) | n),  # IPv4-mapped
        ipaddress.IPv6Address((0x64FF9B << 96) | n),  # NAT64
        ipaddress.IPv6Address((0x2002 << 112) | (n << 80)),  # 6to4
        ipaddress.IPv6Address((0x20010000 << 96) | (n << 64) | _PUBLIC_CLIENT),  # Teredo server
        ipaddress.IPv6Address((0x20010000 << 96) | (_PUBLIC_SERVER << 64) | (~n & 0xFFFFFFFF)),
    ):
        assert not is_public_address(embedded)


@pytest.mark.property
@given(_BLOCKED_V4)
def test_blocked_ipv4_never_passes_in_any_written_form(address: ipaddress.IPv4Address) -> None:
    n = int(address)
    octal = ".".join(f"0{int(part):o}" for part in str(address).split("."))
    text = str(address)
    percent = "".join(f"%{ord(ch):02x}" for ch in text)
    wide = "".join(chr(0xFF10 + int(ch)) if ch.isdigit() else "\u3002" for ch in text)
    for host in (
        text,
        str(n),
        hex(n),
        octal,
        f"{text}.",
        f"[::ffff:{text}]",
        percent,
        wide,
        text.replace(".", "%2e"),
    ):
        with pytest.raises(SsrfViolationError):
            check_url(f"http://{host}/x")


@pytest.mark.property
def test_iana_globally_reachable_exceptions_are_allowed() -> None:
    assert all(is_public_address(a) for a in _GLOBAL_EXCEPTIONS)


@pytest.mark.property
@given(
    st.text(
        alphabet=st.sampled_from(
            [*"abc019.-%:[]@\\/", "\u3002", "\uff11", "\u00e3", "\u200b", "\u00a8", "\uff3c"]
        ),
        max_size=24,
    )
)
def test_whatever_passes_is_canonical_and_stable(host: str) -> None:
    """Any URL check_url accepts comes back canonical: checking it again changes nothing."""
    try:
        checked = check_url(f"http://{host}/x")
    except SsrfViolationError:
        return
    assert check_url(checked) == checked
    netloc = urlsplit(checked).netloc
    assert netloc.isascii()
    assert not any(ch in netloc for ch in "\\%@ ")
