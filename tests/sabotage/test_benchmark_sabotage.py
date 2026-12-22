"""Plant benchmark defects in isolated copies using the domain sabotage harness (#45)."""

import os
import shutil
from pathlib import Path

import pytest
import test_domain_sabotage as harness

pytest.importorskip("sklearn")
pytest.importorskip("skops.io")
pytestmark = [
    pytest.mark.sabotage,
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="mutmut plants its own defects"),
]
GUARDS = ("tests/integration/test_benchmark.py",)
REPORT = "src/uirasu/ml/benchmark.py"
ANSWERS = "src/uirasu/ml/benchmark_llm.py"
DEFECTS = [
    harness.Defect(
        "an invalid answer counts as an abstention",
        REPORT,
        "INVALID if a.failure else a.niche or UNCATEGORIZED",
        "a.niche or UNCATEGORIZED",
        GUARDS,
    ),
    harness.Defect(
        "score the training titles",
        REPORT,
        'test = [r for r in rows if r.split == "test"]',
        'test = [r for r in rows if r.split == "train"]',
        GUARDS,
    ),
    harness.Defect(
        "train on every title",
        REPORT,
        'model.train("niche", rows)',
        'model.train("niche", [Sample(r.id, r.text, r.label, r.group, "train") for r in rows])',
        GUARDS,
    ),
    harness.Defect(
        "accept labels outside the configured niches",
        REPORT,
        "        if different:",
        "        if False:",
        GUARDS,
    ),
    harness.Defect(
        "accept a recording made with other niches",
        ANSWERS,
        "if origin.request != request_facts(niches):",
        "if False:",
        GUARDS,
    ),
    harness.Defect(
        "ignore ids missing from the recording",
        ANSWERS,
        '("missing", missing), ',
        "",
        GUARDS,
    ),
    harness.Defect(
        "ignore a changed title",
        ANSWERS,
        "if answer.text_sha256 != hashes[answer.id]:",
        "if False:",
        GUARDS,
    ),
]


def _add_files(copy: Path) -> None:
    """The harness copies code and configuration. These guards also read data and one page."""
    shutil.copytree(harness.ROOT / "data", copy / "data")
    (copy / "docs").mkdir()
    shutil.copy2(harness.ROOT / "docs/ml-benchmark.md", copy / "docs")


def test_control(tmp_path: Path) -> None:
    harness._copy_tree(tmp_path)
    _add_files(tmp_path)
    result = harness._run_guards(tmp_path, GUARDS)
    assert result.returncode == 0, harness._tail(result)


@pytest.mark.parametrize("defect", DEFECTS, ids=[d.name for d in DEFECTS])
def test_caught(defect: harness.Defect, tmp_path: Path) -> None:
    _add_files(tmp_path)
    harness.test_defect_is_caught(defect, tmp_path)
