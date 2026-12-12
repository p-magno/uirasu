"""Unit tests for the ETag / If-None-Match cache (issue #36)."""

from __future__ import annotations

import pytest

from uirasu.gateway.cache import HttpCache
from uirasu.ports.http_client import HttpMethod, HttpRequest, HttpResponse

URL = "https://feed.example/rss"


def get(url: str = URL, method: HttpMethod = "GET", **headers: str) -> HttpRequest:
    body = b"x" if method in {"POST", "PATCH"} else None
    return HttpRequest(url=url, method=method, headers=headers, body=body)


def response(status: int = 200, body: bytes = b"feed", **headers: str) -> HttpResponse:
    headers = {name.replace("_", "-"): value for name, value in headers.items()}
    return HttpResponse(status=status, headers=headers, body=body, final_url=URL, latency_ms=50)


def not_modified(**headers: str) -> HttpResponse:
    return response(status=304, body=b"", **headers)


@pytest.mark.unit
class TestStoreAndRevalidate:
    def test_empty_cache_sends_no_condition(self) -> None:
        assert HttpCache().conditional_headers(get()) == {}

    def test_200_with_etag_is_stored_and_conditioned(self) -> None:
        cache = HttpCache()
        fresh = response(ETag='"v1"')
        assert cache.resolve(get(), fresh) is fresh
        assert cache.conditional_headers(get()) == {"if-none-match": '"v1"'}

    def test_304_returns_the_cached_body_marked_from_cache(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"', body=b"feed v1"))
        reply = HttpResponse(status=304, headers={}, body=b"", final_url=URL, latency_ms=8)
        served = cache.resolve(get(), reply)
        assert (served.status, served.body, served.from_cache, served.latency_ms) == (
            200,
            b"feed v1",
            True,
            8,
        )

    def test_304_headers_update_the_stored_response(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"', Content_Type="text/xml", Content_Length="4"))
        served = cache.resolve(get(), not_modified(ETag='"v2"', Content_Length="0"))
        assert served.header("etag") == '"v2"'
        assert served.header("content-type") == "text/xml"
        assert served.header("content-length") == "4"  # a 304 says nothing about the body
        assert cache.conditional_headers(get()) == {"if-none-match": '"v2"'}

    def test_304_with_no_store_serves_once_then_forgets(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"', body=b"v1"))
        served = cache.resolve(get(), not_modified(Cache_Control="no-store"))
        assert served.body == b"v1"
        assert cache.conditional_headers(get()) == {}
        assert cache.size_bytes == 0

    def test_304_that_adds_vary_is_served_but_not_kept(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"'))
        assert cache.resolve(get(), not_modified(Vary="Accept")).from_cache
        assert len(cache) == 0

    def test_304_without_a_cached_entry_passes_through(self) -> None:
        reply = not_modified()
        assert HttpCache().resolve(get(), reply) is reply

    def test_new_version_replaces_the_old_one(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"', body=b"one"))
        cache.resolve(get(), response(ETag='"v2"', body=b"three"))
        assert cache.conditional_headers(get()) == {"if-none-match": '"v2"'}
        assert cache.size_bytes == 5


@pytest.mark.unit
class TestWhatIsNotStored:
    @pytest.mark.parametrize(
        "fresh",
        [
            response(),  # no ETag
            response(status=404, ETag='"x"'),
            response(status=201, ETag='"x"'),
            response(ETag='"x"', Cache_Control="private, NO-STORE"),
            response(ETag='"x"', Vary="Accept"),
            response(ETag='"x"', Vary="*"),
        ],
    )
    def test_responses_that_are_not_stored_also_drop_the_old_copy(
        self, fresh: HttpResponse
    ) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"old"', body=b"old"))
        assert cache.resolve(get(), fresh) is fresh
        assert cache.conditional_headers(get()) == {}
        assert cache.size_bytes == 0

    def test_head_never_overwrites_a_get(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"', body=b"body"))
        head = get(method="HEAD")
        assert cache.conditional_headers(head) == {}
        cache.resolve(head, response(ETag='"v1"', body=b""))
        assert cache.resolve(get(), not_modified()).body == b"body"

    def test_requests_with_authorization_bypass_the_cache(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"'))
        private = get(Authorization="Bearer t")
        assert cache.conditional_headers(private) == {}
        mine = response(ETag='"mine"', body=b"mine")
        assert cache.resolve(private, mine) is mine
        assert cache.conditional_headers(get()) == {"if-none-match": '"v1"'}

    @pytest.mark.parametrize("method", ["POST", "PATCH"])
    def test_a_successful_unsafe_request_drops_the_entry(self, method: HttpMethod) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"'))
        cache.resolve(get(method=method), response(status=204, body=b""))
        assert cache.conditional_headers(get()) == {}

    def test_a_failed_unsafe_request_changes_nothing(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"'))
        cache.resolve(get(method="POST"), response(status=500))
        assert cache.conditional_headers(get()) == {"if-none-match": '"v1"'}

    def test_body_larger_than_the_cache_is_not_stored(self) -> None:
        cache = HttpCache(max_bytes=3)
        cache.resolve(get(), response(ETag='"v1"', body=b"four"))
        assert len(cache) == 0


@pytest.mark.unit
class TestKeysAndBounds:
    @pytest.mark.parametrize(
        "variant",
        [
            "HTTPS://FEED.EXAMPLE/rss",
            "https://feed.example:443/rss",
            "https://feed.example/rss#top",
        ],
    )
    def test_spellings_of_the_same_url_share_an_entry(self, variant: str) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"'))
        assert cache.conditional_headers(get(variant)) == {"if-none-match": '"v1"'}

    @pytest.mark.parametrize(
        ("one", "other"),
        [
            ("https://a.example", "https://a.example/"),
            ("http://[2001:db8::1]:8080/x", "http://[2001:db8::1]:8080/x#f"),
        ],
    )
    def test_key_normalization_edges(self, one: str, other: str) -> None:
        cache = HttpCache()
        cache.resolve(get(one), response(ETag='"e"'))
        assert cache.conditional_headers(get(other)) == {"if-none-match": '"e"'}

    def test_least_recently_used_entry_is_dropped(self) -> None:
        cache = HttpCache(max_entries=2)
        cache.resolve(get("https://a.example/1"), response(ETag='"1"'))
        cache.resolve(get("https://a.example/2"), response(ETag='"2"'))
        cache.resolve(get("https://a.example/1"), not_modified())  # 2 becomes the oldest
        cache.resolve(get("https://a.example/3"), response(ETag='"3"'))
        assert len(cache) == 2
        assert cache.conditional_headers(get("https://a.example/2")) == {}
        assert cache.conditional_headers(get("https://a.example/1")) == {"if-none-match": '"1"'}

    def test_total_bytes_are_bounded(self) -> None:
        cache = HttpCache(max_bytes=10)
        cache.resolve(get("https://a.example/1"), response(ETag='"1"', body=b"123456"))
        cache.resolve(get("https://a.example/2"), response(ETag='"2"', body=b"123456"))
        assert len(cache) == 1
        assert cache.size_bytes == 6
        assert cache.conditional_headers(get("https://a.example/1")) == {}

    @pytest.mark.parametrize("name", ["max_entries", "max_bytes"])
    @pytest.mark.parametrize("size", [0, -1, True, 1.5])
    def test_invalid_sizes(self, name: str, size: object) -> None:
        with pytest.raises(ValueError, match=name):
            HttpCache(**{name: size})  # type: ignore[arg-type]


@pytest.mark.unit
class TestBoundaries:
    def test_eviction_keeps_an_exact_byte_count(self) -> None:
        cache = HttpCache(max_bytes=10)
        cache.resolve(get("https://a.example/1"), response(ETag='"1"', body=b"12"))
        cache.resolve(get("https://a.example/2"), response(ETag='"2"', body=b"123"))
        cache.resolve(get("https://a.example/3"), response(ETag='"3"', body=b"12345678"))
        assert (len(cache), cache.size_bytes) == (1, 8)

    def test_a_cache_filled_exactly_keeps_everything(self) -> None:
        cache = HttpCache(max_entries=1, max_bytes=4)
        cache.resolve(get(), response(ETag='"1"', body=b"four"))
        assert (len(cache), cache.size_bytes) == (1, 4)

    def test_different_hosts_never_share_an_entry(self) -> None:
        cache = HttpCache()
        cache.resolve(get("https://a.example/x"), response(ETag='"a"'))
        assert cache.conditional_headers(get("https://b.example/x")) == {}

    def test_a_400_to_an_unsafe_request_changes_nothing(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"'))
        cache.resolve(get(method="PATCH"), response(status=400))
        assert cache.conditional_headers(get()) == {"if-none-match": '"v1"'}


@pytest.mark.unit
class TestSecondReview:
    @pytest.mark.parametrize("etag", ["", "   "])
    def test_blank_etags_are_not_stored(self, etag: str) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag=etag))
        assert len(cache) == 0
        assert cache.conditional_headers(get()) == {}

    def test_a_304_that_blanks_the_etag_serves_but_forgets(self) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"', body=b"v1"))
        assert cache.resolve(get(), not_modified(ETag="")).body == b"v1"
        assert len(cache) == 0

    @pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
    def test_transient_errors_keep_the_copy_for_the_retry(self, status: int) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"'))
        cache.resolve(get(), response(status=status, Retry_After="5"))
        assert cache.conditional_headers(get()) == {"if-none-match": '"v1"'}

    @pytest.mark.parametrize("status", [404, 410, 301])
    def test_other_statuses_drop_the_copy(self, status: int) -> None:
        cache = HttpCache()
        cache.resolve(get(), response(ETag='"v1"'))
        cache.resolve(get(), response(status=status))
        assert cache.conditional_headers(get()) == {}
