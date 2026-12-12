"""Unit tests for the robots.txt guard (issue #37, RFC 9309), with a fake fetch and clock."""

from __future__ import annotations

import asyncio

import pytest

from uirasu.gateway.robots import ROBOTS_MAX_BYTES, RobotsGuard
from uirasu.ports.http_client import (
    RateLimitExhaustedError,
    RedirectLimitError,
    RobotsDisallowedError,
    SsrfViolationError,
    TransportError,
)

RULES = b"User-agent: *\nDisallow: /private\n\nUser-agent: Uirasu\nDisallow: /deals\n"


class FakeSite:
    def __init__(self, answer: tuple[int, bytes] | Exception = (200, RULES)) -> None:
        self.answer = answer
        self.fetched: list[str] = []
        self.now = 0.0

    async def fetch(self, url: str) -> tuple[int, bytes]:
        self.fetched.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def guard(self, **options: object) -> RobotsGuard:
        return RobotsGuard(
            product_token="Uirasu",  # noqa: S106 - the robots.txt product token, not a secret
            fetch=self.fetch,
            clock=lambda: self.now,
            **options,  # type: ignore[arg-type]
        )


def check(guard: RobotsGuard, url: str) -> None:
    asyncio.run(guard.check(url))


@pytest.mark.unit
class TestRules:
    def test_allowed_and_disallowed_paths_for_the_product_token(self) -> None:
        site = FakeSite()
        guard = site.guard()
        check(guard, "https://shop.example/item/1")
        with pytest.raises(RobotsDisallowedError) as caught:
            check(guard, "https://shop.example/deals/today")
        assert caught.value.url == "https://shop.example/deals/today"
        assert site.fetched == ["https://shop.example/robots.txt"]

    def test_robots_txt_itself_is_always_allowed(self) -> None:
        site = FakeSite((500, b""))
        check(site.guard(), "https://shop.example/robots.txt")
        assert site.fetched == []

    def test_origins_are_separate_and_case_insensitive(self) -> None:
        site = FakeSite()
        guard = site.guard()
        check(guard, "https://Shop.Example/a")
        check(guard, "https://shop.example/b")
        check(guard, "http://shop.example/c")
        check(guard, "https://shop.example:8443/d")
        assert site.fetched == [
            "https://shop.example/robots.txt",
            "http://shop.example/robots.txt",
            "https://shop.example:8443/robots.txt",
        ]

    def test_only_the_first_500_kib_are_read(self) -> None:
        body = b"User-agent: *\nAllow: /\n" + b"#" * ROBOTS_MAX_BYTES + b"\nDisallow: /late\n"
        check(FakeSite((200, body)).guard(), "https://shop.example/late")


@pytest.mark.unit
class TestFetchOutcomes:
    @pytest.mark.parametrize("status", [400, 401, 403, 404, 410])
    def test_4xx_allows_everything(self, status: int) -> None:
        check(FakeSite((status, b"")).guard(), "https://shop.example/private")

    @pytest.mark.parametrize(
        "answer",
        [(500, b""), (503, b""), (429, b""), (301, b""), RedirectLimitError("x", url="u", hops=6)],
    )
    def test_unreachable_disallows_everything(self, answer: tuple[int, bytes] | Exception) -> None:
        with pytest.raises(RobotsDisallowedError):
            check(FakeSite(answer).guard(), "https://shop.example/anything")

    @pytest.mark.parametrize(
        "error",
        [
            SsrfViolationError("inside", url="https://shop.example/robots.txt"),
            TransportError("down", url="https://shop.example/robots.txt"),
            RateLimitExhaustedError("busy", url="https://shop.example/robots.txt"),
        ],
    )
    def test_fetches_that_could_not_happen_propagate(self, error: Exception) -> None:
        with pytest.raises(type(error)):
            check(FakeSite(error).guard(), "https://shop.example/x")


@pytest.mark.unit
class TestCache:
    def test_verdict_is_cached_until_the_ttl(self) -> None:
        site = FakeSite()
        guard = site.guard(ttl_seconds=100)
        check(guard, "https://shop.example/a")
        site.now = 99
        check(guard, "https://shop.example/b")
        site.now = 100
        check(guard, "https://shop.example/c")
        assert len(site.fetched) == 2

    def test_unreachable_is_retried_sooner(self) -> None:
        site = FakeSite((503, b""))
        guard = site.guard(unreachable_ttl_seconds=10)
        with pytest.raises(RobotsDisallowedError):
            check(guard, "https://shop.example/a")
        site.answer = (404, b"")
        site.now = 10
        check(guard, "https://shop.example/a")
        assert len(site.fetched) == 2

    def test_least_recently_used_origin_is_forgotten(self) -> None:
        site = FakeSite()
        guard = site.guard(max_origins=2)
        for host in ("a.example", "b.example", "a.example", "c.example", "a.example", "b.example"):
            check(guard, f"https://{host}/x")
        assert [url.split("/")[2] for url in site.fetched] == [
            "a.example",
            "b.example",
            "c.example",
            "b.example",
        ]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"product_token": "Uirasu Bot"}, "product_token"),
        ({"product_token": ""}, "product_token"),
        ({"product_token": None}, "product_token"),
        ({"ttl_seconds": 0}, "ttl_seconds"),
        ({"ttl_seconds": 86401}, "ttl_seconds"),
        ({"unreachable_ttl_seconds": True}, "unreachable_ttl_seconds"),
        ({"max_origins": 0}, "max_origins"),
        ({"max_origins": 1.5}, "max_origins"),
    ],
)
def test_invalid_settings(options: dict[str, object], message: str) -> None:
    settings: dict[str, object] = {"product_token": "Uirasu-Bot", "fetch": FakeSite().fetch}
    settings.update(options)
    with pytest.raises(ValueError, match=message):
        RobotsGuard(**settings)  # type: ignore[arg-type]


@pytest.mark.unit
def test_a_byte_order_mark_does_not_hide_the_first_group() -> None:
    site = FakeSite((200, b"\xef\xbb\xbfUser-agent: *\nDisallow: /\n"))
    with pytest.raises(RobotsDisallowedError):
        check(site.guard(), "https://shop.example/page")
