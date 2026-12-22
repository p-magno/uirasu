"""Configuration, result invariants and public summary checks (ADR 0020)."""

from decimal import Decimal
from pathlib import Path

import pytest

from uirasu.config.enrichment import load_enrichment
from uirasu.config.loader import ConfigError
from uirasu.domain.money import MARKET_BR, MARKET_PT, MARKET_US, Market, Money
from uirasu.enrichment.guard import safe_summary
from uirasu.ports.enricher import Enrichment

pytestmark = pytest.mark.unit
PRICE = Money(Decimal("2.50"), "BRL")


@pytest.mark.parametrize(
    "text",
    [
        "link.test",
        "https://x",
        "@name",
        "Cupom NOVA",
        "coupon",
        "x" * 201,
        "",
        "25",
        "2.51",
        "²",
        "\n",
        "www.x.test",
        "shop。example",
        "mailto:offer",
        "tg:join",
        "t.me/foo",
    ],
)
def test_bad_copy(text: str) -> None:
    assert safe_summary(text, "box 250", PRICE, MARKET_BR) is None


@pytest.mark.parametrize(
    "setting",
    [
        "queue_size=0",
        "concurrency=-1",
        "timeout_seconds=121",
        "pause_seconds=0",
        'base_url="http://user:pass@host.test"',
        'base_url="http://provider.example/v1"',
        'base_url="https://provider.example/v1?key=hidden"',
        'base_url="http://[::1%25lo]:11434"',
        'base_url="http://192.168.0.2:11434"',
        'base_url="http://[::ffff:127.0.0.1]:11434"',
        'base_url="https://provider.example/v1/../admin"',
        'api_key="hidden"',
        'key_env="A B"',
        'model=""',
    ],
)
def test_optional_config(tmp_path: Path, setting: str) -> None:
    assert not load_enrichment(tmp_path).enabled
    (tmp_path / "enrichment.toml").write_text(setting)
    with pytest.raises(ConfigError, match=r"enrichment\.toml") as error:
        load_enrichment(tmp_path)
    assert "hidden" not in str(error.value)


def test_probability() -> None:
    with pytest.raises(ValueError, match="confidence"):
        Enrichment(confidence=1.1)


def test_bare_coupon() -> None:
    assert safe_summary("Use MOON", "Box", PRICE, MARKET_BR, coupon="Moon") is None


@pytest.mark.parametrize(
    ("text", "title", "amount", "market", "kept"),
    [
        ("Nebula por R$ 1.999,90", "Nebula", "1999.90", MARKET_BR, True),
        ("Nebula por R$ 200", "Nebula", "200.00", MARKET_BR, True),
        ("Nebula for $1,999.90", "Nebula", "1999.90", MARKET_US, True),
        ("Nebula por 1 999,90 €", "Nebula", "1999.90", MARKET_PT, True),
        ("RTX 4060", "RTX-4060", "10", MARKET_BR, True),
        ("RTX-4060", "RTX 4060", "10", MARKET_BR, True),
        ("250 500GB", "Nebula 250 500GB", "10", MARKET_PT, True),
        ("R$ 1,000", "Disk 1.000GB", "10", MARKET_BR, False),
        ("R$ 1.999,90", "Nebula", "1999.90", MARKET_US, False),
        ("$1,999.90", "Nebula", "1999.90", MARKET_BR, False),
        ("R$ 19.99", "Nebula", "1999", MARKET_BR, False),
        ("R$ 200,01", "Nebula", "200", MARKET_BR, False),
        ("21 999,90 €", "Nebula", "1999.90", MARKET_PT, False),
        ("1 999,901 €", "Nebula", "1999.90", MARKET_PT, False),
        ("Save 5 1 999,90 €", "Nebula", "1999.90", MARKET_PT, False),
        ("RTX 406", "RTX 4060", "10", MARKET_BR, False),
    ],
)
def test_numbers_follow_the_title_or_the_market_price(
    text: str, title: str, amount: str, market: Market, kept: bool
) -> None:
    price = Money(Decimal(amount), market.currency)
    assert safe_summary(text, title, price, market) == (text if kept else None)


@pytest.mark.parametrize(
    "url",
    [
        "https://provider.example/v1",
        "http://[::1]:11434/v1",
        "http://localhost:11434/v1",
        "http://127.0.0.2:11434/v1",
    ],
)
def test_explicit_endpoint(tmp_path: Path, url: str) -> None:
    (tmp_path / "enrichment.toml").write_text(f'enabled = true\nbase_url = "{url}/"')
    config = load_enrichment(tmp_path)
    assert config.enabled
    assert config.base_url == url
