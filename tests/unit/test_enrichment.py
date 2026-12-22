"""Configuration, result invariants and public summary checks (ADR 0020)."""

from pathlib import Path

import pytest

from uirasu.config.enrichment import load_enrichment
from uirasu.config.loader import ConfigError
from uirasu.enrichment.guard import safe_summary
from uirasu.ports.enricher import Enrichment

pytestmark = pytest.mark.unit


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
    assert safe_summary(text, "box 250", "2.50") is None


@pytest.mark.parametrize(
    "setting",
    [
        "queue_size=0",
        "concurrency=-1",
        "timeout_seconds=121",
        "pause_seconds=0",
        'base_url="http://user:pass@host.test"',
        'api_key="hidden"',
        'api_key_env="A B"',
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
    assert safe_summary("Use MOON", "Box", "2.50", coupon="Moon") is None
