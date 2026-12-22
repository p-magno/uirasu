"""Synthetic split invariants and optional installation (ADR 0019)."""

import json
import re
import subprocess
import sys
import tomllib
import unicodedata
from collections import Counter
from pathlib import Path

import pytest

from uirasu.ml.data import read_data

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("task", "file", "count"), [("niche", "niche_offers", 40), ("comments", "comment_signals", 60)]
)
def test_fixed_split(task: str, file: str, count: int) -> None:
    rows = read_data(Path(f"data/synthetic/{file}.jsonl"), task)
    niches = tomllib.loads(Path("config/examples/niches.toml").read_text())["niches"]
    labels = (
        {"uncategorized", *(n["id"] for n in niches)}
        if task == "niche"
        else {"out_of_stock", "sarcasm", "other"}
    )
    assert {r.label for r in rows} == labels
    counts = Counter((r.label, r.split) for r in rows)
    for label in labels:
        assert counts[label, "test"] >= count // 4
        assert counts[label, "train"] >= 3 * count // 4
    seen: dict[str, str] = {}
    for r in rows:
        folded = unicodedata.normalize("NFKD", r.text.casefold()).encode("ascii", "ignore").decode()
        key = re.sub("[^a-z0-9]", "", folded)
        assert seen.setdefault("text:" + key, r.split) == r.split
        assert seen.setdefault("group:" + r.group, r.split) == r.split


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({}, "duplicate"),
        ({"signal": "yes"}, "signal"),
        ({"text": " "}, "text"),
        ({"group": 1}, "group"),
        ({"split": "validation"}, "split"),
        ({"extra": "x"}, "fields"),
    ],
)
def test_invalid_row(tmp_path: Path, change: dict[str, object], message: str) -> None:
    row = dict(id="x", signal="other", text="qual cor?", group="g", split="train")
    path = tmp_path / "bad.jsonl"
    path.write_text(json.dumps(row) + "\n" + json.dumps(row | change))
    with pytest.raises(ValueError, match=f"bad.jsonl:2: .*{message}"):
        read_data(path, "comments")


def test_base_install() -> None:
    code = """
import sys, runpy
sys.modules['sklearn']=sys.modules['skops']=sys.modules['numpy']=sys.modules['scipy']=None
import uirasu, uirasu.app, uirasu.config.loader, uirasu.domain.niche, uirasu.ports.classifier
import uirasu.ml.metrics
from pathlib import Path
from uirasu.ml.data import read_data
config=uirasu.config.loader.load_config('config/examples')
assert config.niche_classifier().classify('tablet').niche=='tablets'
assert read_data(Path('data/synthetic/comment_signals.jsonl'),'comments')
runpy.run_module('uirasu.ml',run_name='__main__')
"""
    result = subprocess.run(  # noqa: S603 - fixed interpreter and inline import probe
        [sys.executable, "-c", code, "train", "--task", "niche", "--data", "x", "--out", "y"],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert 'pip install "uirasu[ml]"' in result.stderr


def test_niche_ids_and_split_validation(tmp_path: Path) -> None:
    path = tmp_path / "custom.jsonl"
    row = dict(id="1", title="barco", group="boat", niche="nautical", split="train")
    path.write_text(json.dumps(row))
    assert read_data(path, "niche")[0].label == "nautical"
    path.write_text(json.dumps(row) + "\n" + json.dumps(dict(row, id="2", split="test")))
    with pytest.raises(ValueError, match="group"):
        read_data(path, "niche")
    path.write_text(json.dumps(dict(row, niche="!!!")))
    with pytest.raises(ValueError, match="invalid niche"):
        read_data(path, "niche")


def test_internal_import_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    from uirasu.ml.__main__ import main

    original = builtins.__import__

    def missing(name: str, *args: object, **kwargs: object) -> object:
        if name == "uirasu.ml":
            raise ModuleNotFoundError("internal error", name="other_package")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", missing)
    with pytest.raises(ModuleNotFoundError, match="internal error"):
        main(["train", "--task", "niche", "--data", "x", "--out", "y"])
