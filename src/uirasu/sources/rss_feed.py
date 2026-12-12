"""The ``rss`` Source: a permitted public RSS/Atom feed, polled through the gateway (#49).

``RssFeedSource`` polls one feed (``feeds.toml``, ADR 0040) through an ``HttpClient``, in
production the Egress HTTP Gateway (ADR 0015), so robots.txt, per-domain rate limits, and the ETag
cache apply. Each poll:

- a ``304`` answered from the cache, or any non-2xx answer, yields nothing (a refusal is logged,
  never worked around, ADR 0003); a rate limit the gateway gave up on is logged and waits for the
  next poll; a feed that cannot be read (not XML, a DTD, too large, ADR 0039) is logged too;
- every item not seen before becomes a ``SourcePost``, oldest first, with the item's publication
  time (never later than now) as its post and observation time. Items published more than
  ``max_age_hours`` ago are not published.

The price follows ADR 0041: the feed's ``price_field`` when it has one, otherwise the title only
when it holds exactly one price in the feed's Market format and does not mention installments.
Every skipped item is logged once, with its whole title and the reason, so its patterns can later
become per-feed rules.

``rss_source(source_id)`` is the entry-point factory (``uirasu.sources``: ``rss``, ADR 0037): it
reads the file named by ``UIRASU_FEEDS`` and builds its own gateway.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache

from uirasu import __version__
from uirasu.config.feeds import FeedConfig, load_feeds
from uirasu.config.loader import ConfigError
from uirasu.domain.money import Market, currency_symbol, parse_price
from uirasu.domain.offer import RawOffer
from uirasu.gateway.client import EgressHttpGateway
from uirasu.ports.http_client import (
    HttpClient,
    HttpRequest,
    RateLimitExhaustedError,
    ResponseTooLargeError,
)
from uirasu.ports.source import SourceEvent, SourcePost
from uirasu.sources.feed_parser import FeedError, FeedItem, parse_feed

__all__ = [
    "FEEDS_ENV",
    "FEED_MAX_BYTES",
    "RssFeedSource",
    "TitlePrice",
    "rss_source",
    "title_price",
]

FEEDS_ENV = "UIRASU_FEEDS"
FEED_MAX_BYTES = 2 * 1024 * 1024
USER_AGENT = f"Uirasu/{__version__} (+https://github.com/p-magno/uirasu)"
ROBOTS_AGENT = "Uirasu"  # the product token robots.txt rules are matched against
_MAX_POST_ID = 200
_INSTALLMENT_WORDS = frozenset({"juros", "parcela", "parcelas", "parcelado", "parcelamento"})
_log = logging.getLogger("uirasu.sources.rss")


@dataclass(frozen=True, slots=True)
class TitlePrice:
    """The price text found for an item, or why there is none."""

    text: str | None
    reason: str | None


@cache
def _price_pattern(market: Market) -> re.Pattern[str]:
    symbol, prefix = currency_symbol(market)
    escaped = re.escape(symbol)
    if prefix:  # "R$ 299,90", "$49.99"; never the "$" inside "R$"
        return re.compile(rf"(?<![\w$]){escaped}\s?\d[\d.,]*")
    return re.compile(rf"(?<![\w.,])\d[\d.,]*\s?{escaped}")  # "49,99 €"


def _mentions_installments(title: str) -> bool:
    words = [word.strip("()[]{}.,;:!?") for word in title.casefold().split()]
    for index, word in enumerate(words):
        if word in _INSTALLMENT_WORDS:
            return True
        if word.endswith("x") and word[:-1].isdigit():  # "10x"
            return True
        if word == "x" and index > 0 and words[index - 1].isdigit():  # "12 x"
            return True
    return False


def title_price(title: str, market: Market) -> TitlePrice:
    """The only price in ``title`` (ADR 0041), or the reason it has none to use."""
    found = []
    for match in _price_pattern(market).finditer(title):
        text = match.group().rstrip(".,")
        try:
            parse_price(text, market)
        except ValueError:
            continue  # looks like a price but is not one ("R$ 1.2.3")
        found.append(text)
    if not found:
        return TitlePrice(None, "no price")
    if len(found) > 1:
        return TitlePrice(None, "several prices")
    if _mentions_installments(title):
        return TitlePrice(None, "installment price")
    return TitlePrice(found[0], None)


def _post_id(key: str) -> str:
    """The item's id, or a stable hash when it is too long or unprintable for a post id."""
    if len(key) <= _MAX_POST_ID and key.isprintable() and key == key.strip():
        return key
    return hashlib.sha256(key.encode()).hexdigest()


class RssFeedSource:
    """A Source that polls one RSS/Atom feed; see the module docstring."""

    def __init__(
        self,
        source_id: str,
        feed: FeedConfig,
        client: HttpClient,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        polls: int | None = None,
        closer: Callable[[], Awaitable[None]] | None = None,
        max_seen: int = 10_000,
    ) -> None:
        if feed.source != source_id:
            raise ValueError(f"the feed serves Source {feed.source!r}, not {source_id!r}.")
        self._id = source_id
        self._feed = feed
        self._client = client
        self._sleep = sleep
        self._clock = clock
        self._polls = polls
        self._closer = closer
        self._max_seen = max_seen
        self._seen: OrderedDict[str, None] = OrderedDict()

    @property
    def id(self) -> str:
        return self._id

    async def events(self) -> AsyncIterator[SourceEvent]:
        """Poll the feed every ``poll_minutes`` and yield the posts of new items."""
        done = 0
        try:
            while self._polls is None or done < self._polls:
                if done:
                    await self._sleep(self._feed.poll_minutes * 60)
                for post in await self._poll():
                    yield post
                done += 1
        finally:
            if self._closer is not None:
                await self._closer()

    async def _poll(self) -> list[SourcePost]:
        request = HttpRequest(url=self._feed.url, max_body_bytes=FEED_MAX_BYTES)
        try:
            response = await self._client.fetch(request)
            if not response.ok:
                _log.warning(
                    "feed answered an error status",
                    extra={"source": self.id, "status": response.status},
                )
                return []
            if response.from_cache:
                return []  # 304: the feed has not changed since the last poll
            items = parse_feed(response.body, price_field=self._feed.price_field)
        except RateLimitExhaustedError as error:
            _log.warning(
                "feed rate limited",
                extra={"source": self.id, "retry_after_seconds": error.retry_after_seconds},
            )
            return []
        except (FeedError, ResponseTooLargeError) as error:
            _log.error("feed could not be read", extra={"source": self.id, "reason": str(error)})
            return []
        now = self._clock()
        posts = [self._post(item, now) for item in reversed(items)]  # feeds list newest first
        return [post for post in posts if post is not None]

    def _remember(self, post_id: str) -> bool:
        """Whether ``post_id`` is new; remembers it (the oldest are forgotten past the limit)."""
        if post_id in self._seen:
            return False
        self._seen[post_id] = None
        while len(self._seen) > self._max_seen:
            self._seen.popitem(last=False)
        return True

    def _skip(self, post_id: str | None, item: FeedItem, reason: str) -> None:
        _log.info(
            "feed item skipped",
            extra={"source": self.id, "post_id": post_id, "reason": reason, "title": item.title},
        )

    def _price(self, item: FeedItem) -> TitlePrice:
        if self._feed.price_field is None:
            return title_price(item.title, self._feed.market)
        if item.price_text is None:
            return TitlePrice(None, "no price field")
        try:
            parse_price(item.price_text, self._feed.market)
        except ValueError:
            return TitlePrice(None, "unreadable price field")
        return TitlePrice(item.price_text, None)

    def _post(self, item: FeedItem, now: datetime) -> SourcePost | None:
        key = item.id or item.link
        if key is None:
            self._skip(None, item, "no link")
            return None
        post_id = _post_id(key)
        if not self._remember(post_id):
            return None
        published = item.published
        if published is not None and now - published > timedelta(hours=self._feed.max_age_hours):
            return None  # an old item: publishing it now would announce a stale deal
        if not item.title:
            self._skip(post_id, item, "no title")
            return None
        if item.link is None:
            self._skip(post_id, item, "no link")
            return None
        price = self._price(item)
        if price.text is None:
            self._skip(post_id, item, price.reason or "no price")
            return None
        moment = now if published is None else min(published, now)
        offer = RawOffer(
            title=item.title, price=price.text, source=self.id, observed_at=moment, url=item.link
        )
        return SourcePost(self.id, post_id, moment, offer)


def rss_source(source_id: str) -> RssFeedSource:
    """Entry-point factory (``uirasu.sources``: ``rss``): the feed of ``source_id`` in the file
    named by ``UIRASU_FEEDS``, polled through its own Egress HTTP Gateway."""
    path = os.environ.get(FEEDS_ENV, "").strip()
    if not path:
        raise ConfigError(f"set {FEEDS_ENV} to the path of the feeds.toml file (ADR 0040).")
    feed = load_feeds(path).for_source(source_id)
    gateway = EgressHttpGateway(user_agent=USER_AGENT, product_token=ROBOTS_AGENT)
    return RssFeedSource(source_id, feed, gateway, closer=gateway.close)
