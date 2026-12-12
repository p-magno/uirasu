"""ETag / If-None-Match conditional HTTP cache (ADR 0003).

The gateway asks ``conditional_headers(url)`` before a GET and sends ``If-None-Match`` when it has
an ETag; ``resolve(url, response)`` then returns the cached response (marked ``from_cache``) on
``304 Not Modified``, stores a fresh ``200`` that carries an ETag (unless ``Cache-Control:
no-store``), and passes everything else through. The cache lives in memory and keeps at most
``max_entries`` URLs, dropping the least recently used.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field, replace

from uirasu.ports.http_client import HttpResponse

__all__ = ["HttpCache"]

_NOT_MODIFIED = 304
_OK = 200


@dataclass
class HttpCache:
    """In-memory, size-bounded ETag cache keyed by request URL."""

    max_entries: int = 1000
    _entries: OrderedDict[str, tuple[str, HttpResponse]] = field(
        default_factory=OrderedDict, repr=False
    )

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_entries, bool)
            or not isinstance(self.max_entries, int)
            or self.max_entries < 1
        ):
            raise ValueError("max_entries must be a positive int.")

    def conditional_headers(self, url: str) -> dict[str, str]:
        """``{"if-none-match": etag}`` when ``url`` is cached, else ``{}``."""
        entry = self._entries.get(url)
        return {} if entry is None else {"if-none-match": entry[0]}

    def resolve(self, url: str, response: HttpResponse) -> HttpResponse:
        """The response to hand to the caller, updating the cache on the way."""
        if response.status == _NOT_MODIFIED:
            entry = self._entries.get(url)
            if entry is None:
                return response  # nothing cached: the caller sees the 304 itself
            self._entries.move_to_end(url)
            return replace(entry[1], latency_ms=response.latency_ms, from_cache=True)
        etag = response.header("etag")
        cache_control = (response.header("cache-control") or "").lower()
        if response.status == _OK and etag and "no-store" not in cache_control:
            self._entries[url] = (etag, response)
            self._entries.move_to_end(url)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
        elif "no-store" in cache_control:
            self._entries.pop(url, None)
        return response

    def __len__(self) -> int:
        return len(self._entries)
