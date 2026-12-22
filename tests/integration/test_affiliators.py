"""The pipeline with the Shopee Affiliator, with and without an affiliate id (#46, ADR 0095)."""

from __future__ import annotations

import asyncio
import shutil
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from uirasu.app.engine import Engine
from uirasu.app.runner import build_engine
from uirasu.config.loader import ConfigError, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.offer import RawOffer
from uirasu.ports.source import SourcePost

pytestmark = pytest.mark.integration

FAKE_ID = "10000000001"  # synthetic
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CLEAN = "https://shopee.com.br/product/111/222"
# Another affiliate's landing: none of their ids may leave.
THEIRS = (
    "https://shopee.com.br/opaanlp/111/222?affiliate_id=999&utm_source=an_888"
    "&mmp_pid=an_888&utm_content=theirtag----&sub_id=theirtag"
)
TAGS = {"public-general": "general", "public-hardware": "hardware"}


def config_folder(tmp_path: Path, tags: dict[str, str] = TAGS) -> Path:
    folder = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG, folder)
    routing = folder / "routing.toml"
    text = routing.read_text(encoding="utf-8")
    for destination in TAGS:
        text = text.replace(f'attribution_tag = "{TAGS[destination]}"\n', "")
        if destination in tags:
            line = f'id = "{destination}"\n'
            text = text.replace(line, f'{line}attribution_tag = "{tags[destination]}"\n')
    routing.write_text(text, encoding="utf-8")
    return folder


def post(url: str = THEIRS) -> SourcePost:
    raw = RawOffer(
        title="Water Cooler 240mm ARGB",
        price="199,90",
        source="example",
        observed_at=NOW,
        url=url,
        store="shopee",
    )
    return SourcePost("example", "1", NOW, raw)


def publish(folder: Path, affiliator: str | None, capsys: pytest.CaptureFixture[str]) -> Engine:
    engine, _sources = build_engine(folder, affiliator)
    engine.clock = lambda: NOW
    asyncio.run(engine.handle(post()))
    return engine


def test_without_an_id_the_output_is_byte_for_byte_the_same(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SHOPEE_AFFILIATE_ID", raising=False)
    publish(config_folder(tmp_path), None, capsys)
    before = capsys.readouterr().out
    publish(config_folder(tmp_path / "other", {}), "shopee", capsys)
    assert capsys.readouterr().out == before
    assert CLEAN in before
    assert "an_redir" not in before


def test_with_an_id_each_channel_gets_its_own_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SHOPEE_AFFILIATE_ID", FAKE_ID)
    engine = publish(config_folder(tmp_path), "shopee", capsys)
    out = capsys.readouterr().out
    links = [line for line in out.split() if "an_redir" in line]
    assert links
    for link in links:
        sent = parse_qs(urlsplit(link).query)
        assert sent["origin_link"] == [CLEAN]
        assert sent["affiliate_id"] == [FAKE_ID]
        assert sent["sub_id"] == ["hardware----"]
    assert "999" not in out
    assert "888" not in out
    assert "theirtag" not in out
    # The Offer keeps its Canonical URL: dedup, price history and product key never see the id.
    stored = engine.offers.get("example", "1")
    assert stored is not None
    assert str(stored.offer.url) == CLEAN
    assert stored.offer.product_key.value == "shopee:111.222"


def test_an_edit_keeps_the_same_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SHOPEE_AFFILIATE_ID", FAKE_ID)
    engine = publish(config_folder(tmp_path), "shopee", capsys)
    first = [w for w in capsys.readouterr().out.split() if "an_redir" in w]
    assert asyncio.run(engine.add_details("example", "1", ("Resumo.",))) == 1
    assert [w for w in capsys.readouterr().out.split() if "an_redir" in w] == first


def test_a_missing_tag_stops_the_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHOPEE_AFFILIATE_ID", FAKE_ID)
    with pytest.raises(ValueError, match="attribution_tag"):
        build_engine(config_folder(tmp_path, {"public-general": "general"}), "shopee")


def test_two_channels_cannot_share_a_tag(tmp_path: Path) -> None:
    folder = config_folder(tmp_path, {"public-general": "same", "public-hardware": "same"})
    with pytest.raises(ConfigError, match="attribution_tag"):
        load_config(folder)


def test_a_bad_tag_names_the_file_and_key(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"routing\.toml.*attribution_tag"):
        load_config(config_folder(tmp_path, {"public-general": "a-b"}))
