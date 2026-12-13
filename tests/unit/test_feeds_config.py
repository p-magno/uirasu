"""The RSS plugin's own feeds.toml (issue #49, ADR 0040)."""

from __future__ import annotations

from pathlib import Path

import pytest

from uirasu.config.feeds import FeedsConfig, load_feeds
from uirasu.config.loader import ConfigError
from uirasu.domain.money import MARKET_BR

pytestmark = pytest.mark.unit

EXAMPLE = Path(__file__).resolve().parents[2] / "config" / "examples" / "feeds.toml"

VALID = """
[[feeds]]
source = "promo-feed"
url = "https://deals.example/feed.xml"
market = "BR"

[[feeds]]
source = "atom-feed"
url = "http://deals.example/atom"
market = "BR"
poll_minutes = 30
max_age_hours = 6
price_field = "merchant@price"
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "feeds.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_valid_file_with_defaults(tmp_path: Path) -> None:
    feeds = load_feeds(write(tmp_path, VALID))
    assert isinstance(feeds, FeedsConfig)
    promo = feeds.for_source("promo-feed")
    assert (promo.url, promo.market, promo.poll_minutes, promo.max_age_hours) == (
        "https://deals.example/feed.xml",
        MARKET_BR,
        10,
        24,
    )
    assert promo.price_field is None
    atom = feeds.for_source("atom-feed")
    assert (atom.poll_minutes, atom.max_age_hours, atom.price_field) == (30, 6, "merchant@price")


def test_the_example_file_loads() -> None:
    assert load_feeds(EXAMPLE).feeds


def test_an_unknown_source_names_the_known_ones(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"no feed for Source 'other'.*atom-feed, promo-feed"):
        load_feeds(write(tmp_path, VALID)).for_source("other")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (VALID.replace("url =", "urll =", 1), r"feeds\[0\]\.urll"),
        (VALID.replace("https://deals.example/feed.xml", "ftp://deals.example/f"), "http"),
        (VALID.replace("https://deals.example/feed.xml", "https:///feed"), "host"),
        (VALID.replace('market = "BR"', 'market = "XX"', 1), r"feeds\[0\]\.market"),
        (VALID.replace('"atom-feed"', '"promo-feed"'), "twice"),
        (VALID.replace("poll_minutes = 30", "poll_minutes = 0"), "poll_minutes"),
        (VALID.replace("poll_minutes = 30", "poll_minutes = 1441"), "poll_minutes"),
        (VALID.replace("max_age_hours = 6", "max_age_hours = 0"), "max_age_hours"),
        (VALID.replace('"merchant@price"', '"a@b@c"'), "price_field"),
        (VALID.replace('"promo-feed"', '"Promo Feed"'), r"feeds\[0\]\.source"),
        ("feeds = []", "feeds"),
        ("[[feeds", "invalid TOML"),
    ],
)
def test_invalid_files_stop_with_the_key(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message) as error:
        load_feeds(write(tmp_path, text))
    assert str(error.value).startswith("feeds.toml")


def test_a_missing_file_is_named(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"feeds\.toml: file not found"):
        load_feeds(tmp_path / "feeds.toml")


def test_a_feeds_file_that_links_outside_its_folder_is_refused(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    outside = write(shared, VALID)
    own = tmp_path / "own"
    own.mkdir()
    (own / outside.name).symlink_to(outside)
    with pytest.raises(ConfigError, match=r"points outside the configuration folder"):
        load_feeds(own / outside.name)
