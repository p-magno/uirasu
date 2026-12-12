"""Property tests: no address inside a non-public range ever passes the SSRF guard (issue #35)."""

from __future__ import annotations

import ipaddress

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


@pytest.mark.property
@given(_BLOCKED_V4)
def test_ipv6_forms_that_embed_a_blocked_ipv4_are_refused(address: ipaddress.IPv4Address) -> None:
    n = int(address)
    for embedded in (
        ipaddress.IPv6Address((0xFFFF << 32) | n),  # IPv4-mapped
        ipaddress.IPv6Address((0x64FF9B << 96) | n),  # NAT64
        ipaddress.IPv6Address((0x2002 << 112) | (n << 80)),  # 6to4
    ):
        assert not is_public_address(embedded)


@pytest.mark.property
@given(_BLOCKED_V4)
def test_blocked_ipv4_never_passes_in_any_written_form(address: ipaddress.IPv4Address) -> None:
    n = int(address)
    octal = ".".join(f"0{int(part):o}" for part in str(address).split("."))
    for host in (str(address), str(n), hex(n), octal, f"{address}.", f"[::ffff:{address}]"):
        with pytest.raises(SsrfViolationError):
            check_url(f"http://{host}/x")


@pytest.mark.property
def test_iana_globally_reachable_exceptions_are_allowed() -> None:
    assert all(is_public_address(a) for a in _GLOBAL_EXCEPTIONS)
