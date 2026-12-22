"""Remote billing must be explicit before the gateway opens (ADR 0021)."""

import shutil
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from uirasu.app.runner import main
from uirasu.demo import DEFAULT_CONFIG
from uirasu.enrichment.openai_compatible import OpenAICompatible
from uirasu.ports.enricher import Enrichment

pytestmark = pytest.mark.integration


def test_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = tmp_path / "rules"
    shutil.copytree(DEFAULT_CONFIG, directory)
    settings = directory / "enrichment.toml"
    args = ["--config", str(directory), "--once"]
    remote = 'enabled=true\nbase_url="https://orbit.example/v1"\n'
    settings.write_text(remote)
    with pytest.raises(SystemExit):
        main(args)
    assert "daily_usd" in capsys.readouterr().err
    settings.write_text(
        remote
        + """[routing]
local_path="missing.skops"
strong="nova"
[budget]
daily_usd="1"
[prices.local-model]
input="1"
output="3"
[prices.nova]
input="2"
output="5"
"""
    )
    with pytest.raises(SystemExit):
        main(args)
    assert "--database" in capsys.readouterr().err
    monkeypatch.setitem(sys.modules, "uirasu.ml.model", None)
    calls = AsyncMock(return_value=Enrichment(confidence=0.9))
    monkeypatch.setattr(OpenAICompatible, "enrich", calls)
    assert main([*args, "--database", str(tmp_path / "state.db")]) == 0
    assert calls.await_count > 0
