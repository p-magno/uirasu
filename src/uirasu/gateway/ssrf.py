"""SSRF defense and redirect-hop policy for the Egress HTTP Gateway (ADR 0003, ADR 0015).

Pure and zero-I/O: nothing here resolves names or opens sockets. The gateway adapter resolves the
host itself and calls ``check_resolved`` with every address it got, then connects only to those
addresses, so a name cannot resolve to a public address here and to an internal one later.

An address is allowed only when it is globally routable unicast. Refused: private, loopback,
link-local, unspecified, multicast, shared/CGNAT (``100.64.0.0/10``), reserved, documentation and
benchmark ranges, and every IPv6 form that embeds an IPv4 address (IPv4-mapped ``::ffff:0:0/96``,
NAT64 ``64:ff9b::/96``, 6to4 ``2002::/16``, Teredo) when the embedded address is not public.

URLs are checked before every hop, and ``check_url`` returns the URL rebuilt with the host it
checked, so the adapter requests exactly that host:

- the host is IDNA-normalized first (full-width digits, ideographic dots, and invisible characters
  fold the way the HTTP client folds them), so a full-width ``127.0.0.1`` is checked as such;
- backslashes, spaces, control characters, credentials, and invalid ports are refused, because
  parsers disagree on them (``http://127.0.0.1\\@example.com``);
- after normalization the host must be a canonical dotted-decimal IPv4, a valid IPv6 literal, or a
  well-formed DNS name (letters, digits, and hyphens in labels of up to 63 characters, at least one
  dot, a last label starting with a letter, at most one trailing dot). Everything else is refused
  rather than interpreted: percent-encoding, legacy IPv4 spellings (``2130706433``, ``0x7f.1``,
  ``0127.0.0.1``, ``127.1``), single-label names such as ``intranet``, empty labels, and
  ``localhost`` names (RFC 6761);
- IPv6 zone identifiers and deprecated site-local addresses (``fec0::/10``) are refused.
"""

from __future__ import annotations

import contextlib
import ipaddress
import re
import socket
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

from uirasu.ports.http_client import RedirectLimitError, SsrfViolationError

__all__ = ["RedirectPolicy", "check_resolved", "check_url", "is_public_address", "parse_address"]

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_ALLOWED_SCHEMES = frozenset({"http", "https"})
_DEFAULT_PORTS = {"http": 80, "https": 443}
_DOTTED_QUAD = re.compile(r"\d+(?:\.\d+){3}")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
# Segments no client or server rewrites: no dot segments, escapes, parameters, or empty segments.
_PLAIN_PATH = re.compile(r"(?:/[A-Za-z0-9_-][A-Za-z0-9._~:-]*)*")
_MAX_NAME = 253
_MAX_PORT = 65535


def parse_address(host: str) -> IPAddress | None:
    """The IP address ``host`` denotes, including legacy IPv4 forms, or ``None`` for a name."""
    candidate = host.strip("[]")
    if ":" not in candidate and candidate.endswith("."):
        candidate = candidate[:-1]  # "127.0.0.1." resolves like "127.0.0.1"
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
    return None


def is_public_address(address: IPAddress) -> bool:
    """Whether ``address`` is globally routable unicast (and so may be contacted)."""
    if isinstance(address, ipaddress.IPv6Address):
        if address.scope_id is not None or address.is_site_local:
            return False
        if address.teredo is not None:
            server, client = address.teredo
            return is_public_address(server) and is_public_address(client)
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


def _canonical_host(raw_host: str, url: str) -> tuple[str, IPAddress | None]:
    """The ASCII host an HTTP client would connect to, and its address if it is a literal.

    Only canonical IPv4, valid IPv6, and well-formed DNS names pass (see the module docstring).
    """
    folded = unicodedata.normalize("NFKC", raw_host)
    if not folded.isascii():
        try:
            folded = folded.encode("idna").decode("ascii")
        except UnicodeError:
            raise SsrfViolationError(
                f"host {raw_host!r} is not a valid hostname", url=url
            ) from None
    host = folded.lower()
    if _is_localhost(host):
        raise SsrfViolationError(f"host {raw_host!r} is a localhost name", url=url)
    if ":" in host:
        try:
            return host, ipaddress.IPv6Address(host)
        except ValueError:
            raise SsrfViolationError(f"host {raw_host!r} is not a valid IPv6", url=url) from None
    if host.endswith("."):
        host = host[:-1]
    if _DOTTED_QUAD.fullmatch(host):
        try:
            return host, ipaddress.IPv4Address(host)
        except ValueError:  # leading zeros (octal ambiguity) or octets above 255
            raise SsrfViolationError(f"host {raw_host!r} is an ambiguous IPv4", url=url) from None
    labels = host.split(".")
    if (
        len(host) > _MAX_NAME
        or len(labels) < 2  # a name needs a dot: no single-label hosts such as 'intranet'
        or not all(_LABEL.fullmatch(label) for label in labels)
        or not labels[-1][0].isalpha()  # "1.2.3" is not a name; "xn--p1ai" starts with x
    ):
        raise SsrfViolationError(f"host {raw_host!r} is not a well-formed public name", url=url)
    return host, None


def _is_localhost(host: str) -> bool:
    name = host.rstrip(".").lower()
    return name == "localhost" or name.endswith(".localhost")


def is_loopback_literal(host: str) -> bool:
    """Only 127/8 and ::1, including on Python versions treating mapped addresses as local."""
    if "%" in host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        return str(address) == "::1"
    return address.is_loopback


def loopback_origin(url: str) -> str | None:
    """Recognize only literal loopback or exact localhost, never DNS aliases (ADR 0020)."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme not in _ALLOWED_SCHEMES or parts.username is not None:
        return None
    if host != "localhost" and not is_loopback_literal(host):
        return None
    authority = f"[{host}]" if ":" in host else host
    if parts.port is not None:
        authority += f":{parts.port}"
    if authority != parts.netloc.lower():
        return None
    return f"{parts.scheme}://{authority}"


def check_url(url: str, *, local_origin: str | None = None) -> str:
    """Refuse a URL whose host is a non-public address or a ``localhost`` name.

    Returns the URL when it may be requested (its name, if any, still has to pass
    ``check_resolved`` after the adapter resolves it).

    Raises:
        SsrfViolationError: for a non-http(s) scheme, a missing host, a ``localhost`` name, or a
            literal (or legacy-form) address that is not public.
    """
    if not isinstance(url, str):
        raise TypeError(f"expected a URL string, got {type(url).__name__}.")
    if "\\" in url or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise SsrfViolationError("URL has backslashes, spaces, or control characters", url=url)
    try:
        parts = urlsplit(url)
    except ValueError:
        raise SsrfViolationError("URL cannot be parsed", url=url) from None
    scheme = parts.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise SsrfViolationError(f"scheme {parts.scheme!r} is not allowed", url=url)
    if parts.username is not None or parts.password is not None:
        raise SsrfViolationError("URL must not embed credentials", url=url)
    raw_host = parts.hostname
    if not raw_host:
        raise SsrfViolationError("URL has no host", url=url)
    try:
        port = parts.port
    except ValueError:
        raise SsrfViolationError("URL has an invalid port", url=url) from None
    if port is not None and not 1 <= port <= _MAX_PORT:
        raise SsrfViolationError("URL has an invalid port", url=url)
    if local_origin is not None and loopback_origin(url) == local_origin:
        return url
    host, address = _canonical_host(raw_host, url)
    if address is not None and not is_public_address(address):
        raise SsrfViolationError(f"host {raw_host!r} is the non-public address {address}", url=url)
    if address is not None:
        host = str(address)
    netloc = f"[{host}]" if ":" in host else host
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        netloc = f"{netloc}:{port}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, parts.fragment))


@dataclass(frozen=True, slots=True)
class ApiScope:
    """The one API address called with the owner's credentials, exempt from robots.txt (ADR 0103).

    Build it with ``parse``. An address it does not cover is not refused, it only gets the
    ordinary robots.txt check.
    """

    origin: str
    path: str

    @classmethod
    def parse(cls, base_url: str, *, local_origin: str | None = None) -> ApiScope:
        """The scope of ``base_url``: HTTPS, or the loopback origin already allowed.

        Raises:
            SsrfViolationError: if ``check_url`` refuses the address.
            ValueError: for plain HTTP, a query, a fragment, or a path with dot segments or escapes.
        """
        parts = urlsplit(check_url(base_url, local_origin=local_origin))
        path = parts.path.rstrip("/")
        if parts.scheme != "https" and loopback_origin(base_url) is None:
            raise ValueError("The API base URL must be HTTPS or the allowed loopback origin.")
        if "?" in base_url or "#" in base_url or not _PLAIN_PATH.fullmatch(path):
            raise ValueError("The API base URL must have a plain path, no query and no fragment.")
        return cls(f"{parts.scheme}://{parts.netloc}", path)

    def covers(self, checked_url: str) -> bool:
        """Same scheme, host and port, and a path under the base, compared by whole segments."""
        parts = urlsplit(checked_url)
        if f"{parts.scheme}://{parts.netloc}" != self.origin:
            return False
        if not _PLAIN_PATH.fullmatch(parts.path):
            return False
        return parts.path == self.path or parts.path.startswith(self.path + "/")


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
        try:
            joined = urljoin(chain[-1], location.strip())
        except ValueError:
            raise SsrfViolationError("redirect Location cannot be parsed", url=chain[-1]) from None
        target = check_url(joined)
        seen = tuple(chain)
        if _loop_key(target) in {_loop_key(url) for url in seen}:
            raise RedirectLimitError(
                "redirect loop", url=chain[-1], hops=len(seen), chain=seen, loop=True
            )
        if len(seen) > self.max_hops:
            raise RedirectLimitError(
                "too many redirects", url=chain[-1], hops=len(seen), chain=seen
            )
        return target


def _loop_key(url: str) -> str:
    """What makes two URLs the same request: the checked URL without its fragment.

    An earlier hop the caller did not check is compared as written.
    """
    with contextlib.suppress(SsrfViolationError):
        url = check_url(url)
    return url.partition("#")[0]
