"""ETag / If-None-Match conditional HTTP cache (ADR 0003, RFC 9111).

A private, in-memory cache for the gateway's GET requests:

- ``conditional_headers(request)`` gives ``If-None-Match`` when the URL has a stored ETag;
- ``resolve(request, response)`` returns the stored response (marked ``from_cache``) on
  ``304 Not Modified``, with the headers the 304 carries merged in (RFC 9111 §4.3.4); stores a fresh
  ``200`` with a non-blank ETag; and drops the stored entry when any other response arrives for
  the URL, since the old copy may be stale, except a 429 or a 5xx, which says nothing about it.

Only plain GETs are cached: HEAD, requests with ``Authorization``, and responses with ``Vary`` or
``Cache-Control: no-store`` are never stored, and a successful POST or PATCH drops the URL's entry
(RFC 9111 §4.4). URLs are compared with a lowercase scheme and host, the default port dropped,
an empty path as ``/``, and no fragment. Size is bounded by entry count and total body bytes,
least recently used out first.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit, urlunsplit

from uirasu.ports.http_client import HttpRequest, HttpResponse

__all__ = ["HttpCache"]

_NOT_MODIFIED = 304
_OK = 200
_DEFAULT_PORTS = {"http": 80, "https": 443}
_UNSAFE = frozenset({"POST", "PATCH"})
_NOT_MERGED = frozenset({"content-length"})  # a 304 says nothing about the stored body's size
_TOO_MANY_REQUESTS = 429
_SERVER_ERROR = 500


def _cache_key(url: str) -> str:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    netloc = (parts.hostname or "").lower()
    if ":" in netloc:
        netloc = f"[{netloc}]"
    if parts.port is not None and parts.port != _DEFAULT_PORTS.get(scheme):
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))


def _etag(response: HttpResponse) -> str | None:
    """The response's ETag, or ``None`` when it is missing or blank."""
    value = (response.header("etag") or "").strip()
    return value or None


def _no_store(response: HttpResponse) -> bool:
    return "no-store" in (response.header("cache-control") or "").lower()


def _positive_int(value: object, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive int.")


@dataclass
class HttpCache:
    """Private, size-bounded ETag cache for GET requests."""

    max_entries: int = 1000
    max_bytes: int = 32 * 1024 * 1024
    _entries: OrderedDict[str, HttpResponse] = field(default_factory=OrderedDict, repr=False)
    _bytes: int = field(default=0, repr=False)

    def __post_init__(self) -> None:
        _positive_int(self.max_entries, "max_entries")
        _positive_int(self.max_bytes, "max_bytes")

    @staticmethod
    def _cacheable(request: HttpRequest) -> bool:
        return request.method == "GET" and "authorization" not in request.headers

    def conditional_headers(self, request: HttpRequest) -> dict[str, str]:
        """``{"if-none-match": etag}`` when the request's URL is cached, else ``{}``."""
        if not self._cacheable(request):
            return {}
        stored = self._entries.get(_cache_key(request.url))
        etag = None if stored is None else _etag(stored)
        return {} if etag is None else {"if-none-match": etag}

    def resolve(self, request: HttpRequest, response: HttpResponse) -> HttpResponse:
        """The response to hand to the caller, updating the cache on the way."""
        key = _cache_key(request.url)
        if request.method in _UNSAFE and response.status < 400:  # an error changes nothing
            self._drop(key)
            return response
        if not self._cacheable(request):
            return response
        if response.status == _NOT_MODIFIED:
            return self._revalidated(key, response)
        storable = (
            response.status == _OK
            and _etag(response) is not None
            and response.header("vary") is None
            and not _no_store(response)
            and len(response.body) <= self.max_bytes
        )
        transient = response.status == _TOO_MANY_REQUESTS or response.status >= _SERVER_ERROR
        if not transient:  # a 429 or 5xx says nothing about the stored copy: keep it for the retry
            self._drop(key)
        if storable:
            self._store(key, response)
        return response

    def _revalidated(self, key: str, not_modified: HttpResponse) -> HttpResponse:
        stored = self._entries.get(key)
        if stored is None:
            return not_modified  # nothing cached: the caller sees the 304 itself
        headers = dict(stored.headers)
        headers.update(
            (name, value) for name, value in not_modified.headers.items() if name not in _NOT_MERGED
        )
        updated = replace(stored, headers=headers)
        self._drop(key)
        if not _no_store(updated) and updated.header("vary") is None and _etag(updated):
            self._store(key, updated)
        return replace(updated, latency_ms=not_modified.latency_ms, from_cache=True)

    def _store(self, key: str, response: HttpResponse) -> None:
        self._entries[key] = response
        self._bytes += len(response.body)
        while len(self._entries) > self.max_entries or self._bytes > self.max_bytes:
            _, oldest = self._entries.popitem(last=False)
            self._bytes -= len(oldest.body)

    def _drop(self, key: str) -> None:
        stored = self._entries.pop(key, None)
        if stored is not None:
            self._bytes -= len(stored.body)

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def size_bytes(self) -> int:
        """Total body bytes currently stored."""
        return self._bytes
