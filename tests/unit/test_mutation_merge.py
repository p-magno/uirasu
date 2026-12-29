"""Unit tests for joining the parts of a mutation run (scripts/mutation_merge.py)."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "mutation.yml"
MONEY = "uirasu/domain/money.py.meta"


def _script(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


merge = _script("mutation_merge")


def _part(folder: Path, part: int, results: dict[str, int | None], meta: str = MONEY) -> Path:
    """Write what one part of the run uploads: every mutant, with a result only for its own."""
    path = folder / "mutation-parts" / f"mutation-part-{part}" / meta
    path.parent.mkdir(parents=True, exist_ok=True)
    checked = {name: 1.0 for name, code in results.items() if code is not None}
    data = {
        "exit_code_by_key": results,
        "durations_by_key": checked,
        "estimated_durations_by_key": checked,
        "hash_by_function_name": {"x_f": "abc"},
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    path.with_suffix("").write_text("mutated = 1\n", encoding="utf-8")
    return path


def _merged(folder: Path, meta: str = MONEY) -> dict[str, Any]:
    text = (folder / "mutants" / "src" / meta).read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


@pytest.fixture(autouse=True)
def _in_tmp_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


@pytest.mark.unit
def test_every_part_contributes_its_own_results(tmp_path: Path) -> None:
    _part(tmp_path, 0, {"m1": 1, "m2": None, "m3": None})
    _part(tmp_path, 1, {"m1": None, "m2": 0, "m3": None})
    _part(tmp_path, 2, {"m1": None, "m2": None, "m3": -24})
    assert merge.main() == 0
    merged = _merged(tmp_path)
    assert merged["exit_code_by_key"] == {"m1": 1, "m2": 0, "m3": -24}
    assert merged["durations_by_key"] == {"m1": 1.0, "m2": 1.0, "m3": 1.0}
    assert merged["estimated_durations_by_key"] == {"m1": 1.0, "m2": 1.0, "m3": 1.0}
    assert merged["hash_by_function_name"] == {"x_f": "abc"}
    mutated = tmp_path / "mutants" / "src" / "uirasu" / "domain" / "money.py"
    assert mutated.read_text(encoding="utf-8") == "mutated = 1\n"


@pytest.mark.unit
def test_a_missing_part_leaves_its_mutants_unchecked(tmp_path: Path) -> None:
    _part(tmp_path, 0, {"m1": 1, "m2": None})
    assert merge.main() == 0
    assert _merged(tmp_path)["exit_code_by_key"] == {"m1": 1, "m2": None}


@pytest.mark.unit
def test_a_single_part_is_read_without_its_own_folder(tmp_path: Path) -> None:
    """download-artifact drops the folder when only one artifact matches."""
    _part(tmp_path, 0, {"m1": 1, "m2": None})
    parts = tmp_path / "mutation-parts"
    shutil.move(parts / "mutation-part-0" / "uirasu", parts / "uirasu")
    assert merge.main() == 0
    assert _merged(tmp_path)["exit_code_by_key"] == {"m1": 1, "m2": None}


@pytest.mark.unit
def test_a_file_cut_short_by_the_time_limit_counts_as_unchecked(tmp_path: Path) -> None:
    _part(tmp_path, 0, {"m1": 1, "m2": None})
    _part(tmp_path, 1, {"m1": None, "m2": 1}).write_text('{"exit_code_by', encoding="utf-8")
    assert merge.main() == 0
    assert _merged(tmp_path)["exit_code_by_key"] == {"m1": 1, "m2": None}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("second_part", "reason"),
    [
        ({"m1": 0}, "m1 was checked by more than one part"),
        (None, "no part has a readable result file"),
    ],
)
def test_parts_that_cannot_be_trusted_stop_the_merge(
    tmp_path: Path, second_part: dict[str, int | None] | None, reason: str
) -> None:
    first = _part(tmp_path, 0, {"m1": 1})
    if second_part is None:
        first.write_text("", encoding="utf-8")
    else:
        _part(tmp_path, 1, second_part)
    with pytest.raises(ValueError, match=reason):
        merge.main()
    assert not (tmp_path / "mutants").exists()


@pytest.mark.unit
def test_no_part_at_all_fails(tmp_path: Path) -> None:
    assert merge.main() == 2
    (tmp_path / "mutation-parts").mkdir()
    assert merge.main() == 2
    assert not (tmp_path / "mutants").exists()


@pytest.mark.unit
def test_workflow_parts_take_every_mutant_exactly_once() -> None:
    """A mutant outside every part would never be checked; one in two parts would run twice."""
    workflow = WORKFLOW.read_text(encoding="utf-8")
    digits = re.search(r"^ +digit: \[([^\]]+)\]$", workflow, flags=re.MULTILINE)
    assert digits is not None
    selection = re.search(r'mutmut run [^\n]*"([^"\n]*)\$\{DIGIT\}"', workflow)
    assert selection is not None
    patterns = [selection.group(1) + digit.strip() for digit in digits.group(1).split(",")]
    for number in range(1, 2001):
        name = f"uirasu.domain.money.xǁMoneyǁ__add____mutmut_{number}"
        assert sum(fnmatch(name, pattern) for pattern in patterns) == 1, name


@pytest.mark.unit
def test_workflow_always_joins_the_parts_and_keeps_the_report() -> None:
    """One slow or failed part must not cancel the others, hide the report, or skip the gate."""
    workflow = WORKFLOW.read_text(encoding="utf-8")
    parts, _, score = workflow.partition("\n  mutmut:\n")
    score = score.partition("\n  stryker:\n")[0]
    assert "fail-fast: false" in parts
    run_limit = re.search(r"- name: Run mutmut\n +timeout-minutes: (\d+)\n", parts)
    job_limit = re.search(r"\n    timeout-minutes: (\d+)\n", parts)
    assert run_limit is not None
    assert job_limit is not None
    # The step stops first, so the job still has time to upload what was checked.
    assert int(run_limit.group(1)) + 10 <= int(job_limit.group(1))
    assert "\n    needs: mutmut-part\n    if: always()\n" in score
    assert score.index("mutation_merge.py") < score.index("mutation_gate.py --with-diffs")
