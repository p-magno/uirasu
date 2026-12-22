"""Sabotage of the facts-only guard and of the per-Source default (ADR 0044, ADR 0109, #137).

Each case plants one hand-written defect ("from" -> "to") in a copy of ``src`` and runs its guard
tests against it; the suite passes only when every defect makes them fail.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FACTS = "tests/unit/test_facts_only_guard.py"
POLICY = "tests/unit/test_config_loader.py::TestRepublicationPolicy"
ENGINE = "app/engine.py"
FORMATTER = "formatting/formatter.py"
LOADER = "config/loader.py"

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif(
        "MUTANT_UNDER_TEST" in os.environ,
        reason="mutmut runs plant their own defects; the sabotage copies would multiply its cost",
    ),
]

_COUPON = "message = self.formatter.coupon(coupon, link=coupon_page(coupon.store), "

DEFECTS = {
    "the Formatter copies the source text": (
        FORMATTER,
        "title=offer.title,",
        'title=getattr(offer, "post_text", offer.title),',
        FACTS,
    ),
    "the Formatter shows the free-form payment terms": (
        FORMATTER,
        "        lines += list(details)\n",
        "        lines += [*details, *filter(None, [offer.payment_terms])]\n",
        FACTS,
    ),
    "a source photo in the message": (
        FORMATTER,
        "link=link if action is None else action.url,",
        "link=link if action is None else action.url,\n"
        '            preview_url=getattr(offer, "photo_url", None),',
        FACTS,
    ),
    "a Perk takes the source text as its title": (
        ENGINE,
        '" ".join(raw.title.split())',
        '" ".join(getattr(raw, "post_text", raw.title).split())',
        FACTS,
    ),
    "a Coupon carries the post it was read from": (
        ENGINE,
        f"{_COUPON}market=self.market)",
        f"{_COUPON}market=self.market)\n"
        "        message = replace(message, details=(*message.details, event.text))",
        FACTS,
    ),
    "a Phase 2 edit quotes the comments": (
        ENGINE,
        "details=(*self._watch_details(stored.offer, kind, decision), *details),",
        "details=(*details, *(c.text for c in stored.comments)),",
        FACTS,
    ),
    "the opt-out is ignored": (
        LOADER,
        'and "third_party_republication" not in data',
        'and not data.get("third_party_republication")',
        POLICY,
    ),
    "other plugins inherit the default": (
        LOADER,
        'and data.get("plugin") == "telegram"',
        'and data.get("plugin") is not None',
        POLICY,
    ),
}


def _run(tree: Path, *guards: str) -> int:
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("COV_", "COVERAGE")) and key != "PYTEST_ADDOPTS"
    }
    environment["PYTHONPATH"] = str(tree / "src")
    options = ["-q", "-x", "-p", "no:cacheprovider", "-p", "no:cov", "-o", "pythonpath=src"]
    return subprocess.run(  # noqa: S603 - fixed arguments
        [sys.executable, "-m", "pytest", *options, *guards],
        cwd=tree,
        env=environment,
        capture_output=True,
        timeout=600,
        check=False,
    ).returncode


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    copy = tmp_path_factory.mktemp("facts")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in ("src", "tests", "config"):
        shutil.copytree(ROOT / name, copy / name, ignore=ignore)
    shutil.copy(ROOT / "pyproject.toml", copy / "pyproject.toml")
    assert _run(copy, FACTS, POLICY) == 0, "the guard tests must pass without a defect"
    return copy


@pytest.mark.parametrize("name", list(DEFECTS))
def test_the_defect_is_caught(tree: Path, name: str) -> None:
    module, before, after, guard = DEFECTS[name]
    path = tree / "src" / "uirasu" / module
    original = path.read_text(encoding="utf-8")
    assert original.count(before) == 1, f"{before!r} must occur exactly once in {module}"
    path.write_text(original.replace(before, after), encoding="utf-8")
    try:
        assert _run(tree, guard) == 1  # a failed test, not a crash or a collection error
    finally:
        path.write_text(original, encoding="utf-8")
