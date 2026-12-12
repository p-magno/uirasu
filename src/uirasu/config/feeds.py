"""The ``feeds.toml`` of the ``rss`` Source plugin (ADR 0040).

The plugin reads its own file, found through the ``UIRASU_FEEDS`` environment variable (ADR 0037),
so ``sources.toml`` only names the plugin. Each ``[[feeds]]`` entry serves one Source:

- ``source``: the Source id in ``sources.toml``;
- ``url``: the feed address (``http`` or ``https``), fetched through the Egress HTTP Gateway;
- ``market``: the Market of the feed's prices (``"BR"``);
- ``poll_minutes``: how long to wait between polls (1 to 1440, default 10);
- ``max_age_hours``: items published longer ago are not published (default 24);
- ``price_field`` (optional): the element, or ``element@attribute``, that holds the price
  (ADR 0041); without it the price comes from a title with exactly one price.

Validation follows the other TOML files (ADR 0013, ADR 0025): unknown keys and bad values stop
loading with a ``ConfigError`` that names the file and the key.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, Field, StrictInt, model_validator

from uirasu.config.loader import ConfigError, Identifier, MarketField, _Model, _read, _validate
from uirasu.sources.feed_parser import check_price_field

__all__ = ["FEEDS_FILE", "FeedConfig", "FeedsConfig", "load_feeds"]

FEEDS_FILE = "feeds.toml"


def _feed_url(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"}:
        raise ValueError(f"the feed url must start with http:// or https://, got {value!r}")
    if not parts.hostname:
        raise ValueError(f"the feed url has no host: {value!r}")
    return value


def _price_field(value: str) -> str:
    check_price_field(value)
    return value


class FeedConfig(_Model):
    """One feed, read by the Source ``source``."""

    source: Identifier
    url: Annotated[str, AfterValidator(_feed_url)]
    market: MarketField
    poll_minutes: Annotated[StrictInt, Field(ge=1, le=1440)] = 10
    max_age_hours: Annotated[StrictInt, Field(ge=1, le=24 * 365)] = 24
    price_field: Annotated[str, AfterValidator(_price_field)] | None = None


class FeedsConfig(_Model):
    """Every feed of ``feeds.toml``, one per Source."""

    feeds: Annotated[tuple[FeedConfig, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _one_feed_per_source(self) -> FeedsConfig:
        ids = [feed.source for feed in self.feeds]
        twice = sorted({source for source in ids if ids.count(source) > 1})
        if twice:
            raise ValueError(f"a Source can read only one feed; listed twice: {twice}")
        return self

    def for_source(self, source_id: str) -> FeedConfig:
        """The feed of ``source_id``; ``ConfigError`` names the Sources that have one."""
        for feed in self.feeds:
            if feed.source == source_id:
                return feed
        known = ", ".join(sorted(feed.source for feed in self.feeds))
        raise ConfigError(f"{FEEDS_FILE}: no feed for Source {source_id!r} (feeds for: {known})")


def load_feeds(path: str | Path) -> FeedsConfig:
    """Load and validate the feeds file at ``path`` (errors name the file and the key)."""
    file = Path(path)
    return _validate(FeedsConfig, _read(file.parent, file.name), file.name)
