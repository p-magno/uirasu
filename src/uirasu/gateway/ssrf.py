"""SSRF defense and redirect-hop policy for the Egress HTTP Gateway (ADR 0003, ADR 0015).

Pure and zero-I/O: nothing here resolves names or opens sockets. The gateway adapter resolves the
host itself and calls ``check_resolved`` with every address it got, then connects only to those
addresses, so a name cannot resolve to a public address here and to an internal one later.

An address is allowed only when it is globally routable unicast. Refused: private, loopback,
link-local, unspecified, multicast, shared/CGNAT (``100.64.0.0/10``), reserved, documentation and
benchmark ranges, and every IPv6 form that embeds an IPv4 address (IPv4-mapped ``::ffff:0:0/96``,
NAT64 ``64:ff9b::/96``, 6to4 ``2002::/16``, Teredo) when the embedded address is not public.

URLs are checked before every hop. Hosts written as legacy IPv4 forms that system resolvers
accept silently (``2130706433``, ``0x7f.1``, ``0177.0.0.1``, ``127.1``) are read as the address
they denote, and ``localhost`` names (RFC 6761) are refused without resolving them.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from uirasu.ports.http_client import RedirectLimitError, SsrfViolationError

__all__ = ["RedirectPolicy", "check_resolved", "check_url", "is_public_address", "parse_address"]

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_ALLOWED_SCHEMES = frozenset({"http", "https"})


def parse_address(host: str) -> IPAddress | None:
    """The IP address ``host`` denotes, including legacy IPv4 forms, or ``None`` for a name."""
    candidate = host.strip("[]")
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        pass
    if ":" in candidate or not candidate:
        return None
    try:
        # inet_aton is pure parsing (no I/O) and accepts what resolvers accept: 2130706433,
        # 0x7f.1, 0177.0.0.1, 127.1.
        return ipaddress.IPv4Address(socket.inet_aton(candidate))
    except OSError:
        return None


def _embedded_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address in _NAT64:
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    if address.sixtofour is not None:
        return address.sixtofour
    if address.teredo is not None:
        return address.teredo[1]
    return None


def is_public_address(address: IPAddress) -> bool:
    """Whether ``address`` is globally routable unicast (and so may be contacted)."""
    if isinstance(address, ipaddress.IPv6Address):
        embedded = _embedded_ipv4(address)
        if embedded is not None:
            return is_public_address(embedded)
    if address.is_multicast or address.is_unspecified or address.is_loopback:
        return False
    if address.is_link_local or address.is_private or address.is_reserved:
        return False
    if isinstance(address, ipaddress.IPv4Address) and address in _CGNAT:
        return False
    return address.is_global


def _is_localhost(host: str) -> bool:
    name = host.rstrip(".").lower()
    return name == "localhost" or name.endswith(".localhost")


def check_url(url: str) -> str:
    """Refuse a URL whose host is a non-public address or a ``localhost`` name.

    Returns the URL when it may be requested (its name, if any, still has to pass
    ``check_resolved`` after the adapter resolves it).

    Raises:
        SsrfViolationError: for a non-http(s) scheme, a missing host, a ``localhost`` name, or a
            literal (or legacy-form) address that is not public.
    """
    if not isinstance(url, str):
        raise TypeError(f"expected a URL string, got {type(url).__name__}.")
    parts = urlsplit(url)
    if parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise SsrfViolationError(f"scheme {parts.scheme!r} is not allowed", url=url)
    host = parts.hostname
    if not host:
        raise SsrfViolationError("URL has no host", url=url)
    if _is_localhost(host):
        raise SsrfViolationError(f"host {host!r} is a localhost name", url=url)
    address = parse_address(host)
    if address is not None and not is_public_address(address):
        raise SsrfViolationError(f"host {host!r} is the non-public address {address}", url=url)
    return url


def check_resolved(url: str, addresses: Iterable[str | IPAddress]) -> tuple[IPAddress, ...]:
    """Check every address a host resolved to; all must be public (no partial pass).

    Raises:
        SsrfViolationError: if the name resolved to nothing or to any non-public address.
    """
    resolved = []
    for raw in addresses:
        address = raw if isinstance(raw, IPAddress) else parse_address(str(raw))
        if address is None:
            raise SsrfViolationError(f"resolver returned a non-address {raw!r}", url=url)
        if not is_public_address(address):
            raise SsrfViolationError(f"host resolved to the non-public address {address}", url=url)
        resolved.append(address)
    if not resolved:
        raise SsrfViolationError("host resolved to no address", url=url)
    return tuple(resolved)


@dataclass(frozen=True, slots=True)
class RedirectPolicy:
    """Bounded, validated redirect following: every hop is checked before it is requested."""

    max_hops: int = 5

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_hops, bool)
            or not isinstance(self.max_hops, int)
            or self.max_hops < 0
        ):
            raise ValueError("max_hops must be a non-negative int.")

    def next_hop(self, chain: Sequence[str], location: str) -> str:
        """The absolute URL to request next, after the URLs in ``chain`` (the last one redirected).

        ``location`` is the ``Location`` header, possibly relative to the last URL.

        Raises:
            RedirectLimitError: on a loop (the target was already requested) or past ``max_hops``.
            SsrfViolationError: if the target fails ``check_url``.
        """
        if not chain:
            raise ValueError("chain must hold at least the URL that redirected.")
        if not isinstance(location, str) or not location.strip():
            raise SsrfViolationError("redirect without a Location", url=chain[-1])
        target = urljoin(chain[-1], location.strip())
        seen = tuple(chain)
        if target in seen:
            raise RedirectLimitError(
                "redirect loop", url=chain[-1], hops=len(seen), chain=seen, loop=True
            )
        if len(seen) > self.max_hops:
            raise RedirectLimitError(
                "too many redirects", url=chain[-1], hops=len(seen), chain=seen
            )
        return check_url(target)
