"""Plant four defects in isolated Stage 2 copies and check that the guard tests fail."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("sklearn")
pytest.importorskip("skops.io")
pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif(
        "MUTANT_UNDER_TEST" in os.environ, reason="mutmut already plants its own defects"
    ),
]
DEFECTS = {
    "trust everything": ("model.py", "if unknown:", "if False:"),
    "evaluate training data": ("model.py", 'r.split == "test"', 'r.split == "train"'),
    "ignore threshold": ("model.py", "result.confidence >= self.min_confidence", "True"),
    "transpose matrix": (
        "metrics.py",
        "matrix[index[actual]][index[guess]]",
        "matrix[index[guess]][index[actual]]",
    ),
}


def _run(tree: Path) -> int:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("COV_", "COVERAGE", "PYTEST_ADDOPTS"))
    }
    env["PYTHONPATH"] = str(tree / "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # a defect of the same size would reuse a .pyc
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cov", "test_ml_guards.py"],
        cwd=tree,
        env=env,
        timeout=120,
        capture_output=True,
        check=False,
    ).returncode


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("ml")
    shutil.copytree("src", folder / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy("tests/unit/test_ml_guards.py", folder)
    assert _run(folder) == 0
    return folder


@pytest.mark.parametrize("name", DEFECTS)
def test_caught(tree: Path, name: str) -> None:
    module, before, after = DEFECTS[name]
    path = tree / "src" / "uirasu" / "ml" / module
    original = path.read_text()
    assert original.count(before) == 1
    path.write_text(original.replace(before, after))
    try:
        assert _run(tree) == 1
    finally:
        path.write_text(original)
