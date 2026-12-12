"""Unit tests for the ETag / If-None-Match cache (issue #36)."""

from __future__ import annotations

import pytest

from uirasu.gateway.cache import HttpCache
from uirasu.ports.http_client import HttpResponse

URL = "https://feed.example/rss"


def response(status: int = 200, body: bytes = b"feed", **headers: str) -> HttpResponse:
    return HttpResponse(status=status, headers=headers, body=body, final_url=URL, latency_ms=50)


@pytest.mark.unit
class TestHttpCache:
    def test_empty_cache_sends_no_condition(self) -> None:
        assert HttpCache().conditional_headers(URL) == {}

    def test_200_with_etag_is_stored_and_conditioned(self) -> None:
        cache = HttpCache()
        fresh = response(ETag='"v1"')
        assert cache.resolve(URL, fresh) is fresh
        assert cache.conditional_headers(URL) == {"if-none-match": '"v1"'}

    def test_304_returns_the_cached_body_marked_from_cache(self) -> None:
        cache = HttpCache()
        cache.resolve(URL, response(ETag='"v1"', body=b"feed v1"))
        not_modified = HttpResponse(status=304, headers={}, body=b"", final_url=URL, latency_ms=8)
        served = cache.resolve(URL, not_modified)
        assert (served.status, served.body, served.from_cache, served.latency_ms) == (
            200,
            b"feed v1",
            True,
            8,
        )

    def test_304_without_a_cached_entry_passes_through(self) -> None:
        not_modified = response(status=304, body=b"")
        assert HttpCache().resolve(URL, not_modified) is not_modified

    def test_new_version_replaces_the_old_one(self) -> None:
        cache = HttpCache()
        cache.resolve(URL, response(ETag='"v1"'))
        cache.resolve(URL, response(ETag='"v2"', body=b"v2"))
        assert cache.conditional_headers(URL) == {"if-none-match": '"v2"'}

    @pytest.mark.parametrize(
        "fresh",
        [
            response(),  # no ETag
            response(status=404, ETag='"x"'),
            response(status=201, ETag='"x"'),
            response(ETag='"x"', **{"Cache-Control": "private, no-store"}),
        ],
    )
    def test_responses_that_are_not_stored(self, fresh: HttpResponse) -> None:
        cache = HttpCache()
        assert cache.resolve(URL, fresh) is fresh
        assert len(cache) == 0

    def test_no_store_evicts_an_existing_entry(self) -> None:
        cache = HttpCache()
        cache.resolve(URL, response(ETag='"v1"'))
        cache.resolve(URL, response(**{"Cache-Control": "no-store"}))
        assert cache.conditional_headers(URL) == {}

    def test_least_recently_used_entry_is_dropped(self) -> None:
        cache = HttpCache(max_entries=2)
        cache.resolve("https://a.example/1", response(ETag='"1"'))
        cache.resolve("https://a.example/2", response(ETag='"2"'))
        not_modified = HttpResponse(status=304, headers={}, body=b"", final_url=URL)
        cache.resolve("https://a.example/1", not_modified)  # touch 1: 2 becomes the oldest
        cache.resolve("https://a.example/3", response(ETag='"3"'))
        assert len(cache) == 2
        assert cache.conditional_headers("https://a.example/2") == {}
        assert cache.conditional_headers("https://a.example/1") == {"if-none-match": '"1"'}

    @pytest.mark.parametrize("size", [0, -1, True, 1.5])
    def test_invalid_size(self, size: object) -> None:
        with pytest.raises(ValueError, match="max_entries"):
            HttpCache(max_entries=size)  # type: ignore[arg-type]
