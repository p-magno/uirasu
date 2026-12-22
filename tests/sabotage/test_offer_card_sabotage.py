"""Sabotage of the Offer Card guards (issue #146, ADR 0049).

Each case plants one hand-written defect ("from" -> "to") in a copy of ``src`` and runs the card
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
GUARDS = ("tests/unit/test_offer_card.py",)

pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif(
        "MUTANT_UNDER_TEST" in os.environ,
        reason="mutmut runs plant their own defects; the sabotage copies would multiply its cost",
    ),
]

DEFECTS = {
    "no_edit ignored": ("service.py", "if program.no_edit:", "if False:"),
    "flag ignored": ("service.py", "default=False):", "default=True) and False:"),
    "http accepted": ("images.py", 'parts.scheme != "https"', 'parts.scheme == "ftp"'),
    "any host accepted": ("images.py", "not in program.image_hosts", "in ()"),
    "redirect unchecked": ("images.py", "*response.redirects, response.final_url", ""),
    "content type unchecked": ("images.py", "if declared != image.mime:", "if False:"),
    "no size limit": ("images.py", "max_body_bytes=MAX_IMAGE_BYTES", "max_body_bytes=10**9"),
    "no pixel limit": ("images.py", "> MAX_IMAGE_PIXELS", "> 10**12"),
    "warnings on a card": ("cards.py", "or message.warnings", ""),
    "price bug on a card": ("cards.py", "is not AlertKind.PROMOTION", "is None"),
    "lower median shown": ("cards.py", "median.amount > price.amount", "median is not None"),
    "notice back on the card": (
        "cards.py",
        "coupon=message.coupon,\n    )",
        'coupon=message.coupon,\n        disclosure="Link de afiliado",\n    )',
    ),
    "photo cropped": ("cards.py", "ImageOps.contain(picture,", "ImageOps.fit(picture,"),
    "photo blown up": ("cards.py", "_PHOTO_MAX_SCALE = 2 ", "_PHOTO_MAX_SCALE = 20 "),
    "logo stretched": (
        "cards.py",
        "width = round(picture.width * height / picture.height)",
        "width = round(picture.width * height / picture.height * 1.2)",
    ),
    "logo recolored": (
        "cards.py",
        'picture = source.convert("RGBA")',
        'picture = source.convert("LA").convert("RGBA")',
    ),
    "no fallback font": ("cards.py", "_sans(size, weight >= 600) if sans else ", ""),
    "title cut before shrinking": ("cards.py", "if not cut:", "if True:"),
    "header dropped": ("cards.py", "fill=_GRAPHITE)", "fill=style.background)"),
}


def _run(tree: Path) -> int:
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("COV_", "COVERAGE")) and key != "PYTEST_ADDOPTS"
    }
    environment["PYTHONPATH"] = str(tree / "src")
    options = ["-q", "-x", "-p", "no:cacheprovider", "-p", "no:cov", "-o", "pythonpath=src"]
    return subprocess.run(  # noqa: S603 - fixed arguments
        [sys.executable, "-m", "pytest", *options, *GUARDS],
        cwd=tree,
        env=environment,
        capture_output=True,
        timeout=600,
        check=False,
    ).returncode


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    copy = tmp_path_factory.mktemp("cards")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in ("src", "tests"):
        shutil.copytree(ROOT / name, copy / name, ignore=ignore)
    shutil.copy(ROOT / "pyproject.toml", copy / "pyproject.toml")
    assert _run(copy) == 0, "the guard tests must pass without a defect"
    return copy


@pytest.mark.parametrize("name", list(DEFECTS))
def test_the_defect_is_caught(tree: Path, name: str) -> None:
    module, before, after = DEFECTS[name]
    path = tree / "src" / "uirasu" / "media" / module
    original = path.read_text(encoding="utf-8")
    assert original.count(before) == 1, f"{before!r} must occur exactly once in {module}"
    path.write_text(original.replace(before, after), encoding="utf-8")
    try:
        assert _run(tree) == 1
    finally:
        path.write_text(original, encoding="utf-8")
