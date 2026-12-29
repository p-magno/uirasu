"""Unit tests for the mutation testing gate script (scripts/mutation_gate.py, issue #13)."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "mutation_gate", REPO_ROOT / "scripts" / "mutation_gate.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
gate = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gate  # dataclasses look the module up while it is being loaded
_SPEC.loader.exec_module(gate)

DOMAIN = "src/uirasu/domain/money.py"
REST = "src/uirasu/config/loader.py"


@pytest.mark.unit
def test_domain_and_rest_are_scored_separately() -> None:
    results = [
        (DOMAIN, "m1", 1),
        (DOMAIN, "m2", 1),
        (DOMAIN, "m3", 0),
        (REST, "r1", 1),
        (REST, "r2", 0),
    ]
    tallies = gate.tally(results)
    assert (tallies["domain"].detected, tallies["domain"].total) == (2, 3)
    assert (tallies["rest"].detected, tallies["rest"].total) == (1, 2)
    assert tallies["domain"].survivors == [("m3", "survived")]
    assert tallies["rest"].survivors == [("r2", "survived")]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("exit_code", "detected", "undetected", "incomplete", "status"),
    [
        (1, 1, 0, 0, None),  # killed
        (3, 1, 0, 0, None),  # pytest internal error counts as a kill
        (36, 1, 0, 0, None),  # timeout
        (37, 1, 0, 0, None),  # caught by type check
        (-11, 1, 0, 0, None),  # segfault
        (0, 0, 1, 0, "survived"),
        (5, 0, 1, 0, "no tests"),
        (33, 0, 1, 0, "no tests"),
        (35, 0, 1, 0, "suspicious"),
        (99, 0, 1, 0, "suspicious"),  # unknown code is never counted as a kill
        (None, 0, 0, 1, None),  # not checked
        (2, 0, 0, 1, None),  # interrupted
        (34, 0, 0, 0, None),  # skipped
    ],
)
def test_exit_codes_map_to_detected_undetected_or_incomplete(
    exit_code: int | None, detected: int, undetected: int, incomplete: int, status: str | None
) -> None:
    t = gate.tally([(DOMAIN, "m", exit_code)])["domain"]
    assert (t.detected, t.undetected, t.incomplete) == (detected, undetected, incomplete)
    assert t.survivors == ([("m", status)] if status else [])


@pytest.mark.unit
def test_floors_are_70_percent_domain_and_50_percent_rest() -> None:
    at_the_floors = gate.tally(
        [(DOMAIN, f"d{i}", 1 if i < 7 else 0) for i in range(10)]
        + [(REST, f"r{i}", 1 if i < 5 else 0) for i in range(10)]
    )
    assert gate.failures(at_the_floors) == []
    failing = gate.tally(
        [(DOMAIN, f"d{i}", 1 if i < 6 else 0) for i in range(10)]
        + [(REST, f"r{i}", 1 if i < 4 else 0) for i in range(10)]
    )
    assert gate.failures(failing) == ["domain: 60.0% < 70%", "rest: 40.0% < 50%"]


@pytest.mark.unit
def test_empty_rest_group_does_not_fail_the_gate() -> None:
    tallies = gate.tally([(DOMAIN, "m1", 1)])
    assert tallies["rest"].score is None
    assert gate.failures(tallies) == []


@pytest.mark.unit
def test_empty_domain_group_fails_the_gate() -> None:
    assert gate.failures(gate.tally([(REST, "r1", 1)])) == ["domain: no mutants were scored"]


@pytest.mark.unit
def test_partial_run_fails_even_with_a_perfect_score() -> None:
    tallies = gate.tally([(DOMAIN, "m1", 1), (DOMAIN, "m2", None), (REST, "r1", 2)])
    assert gate.failures(tallies) == [
        "domain: 1 mutants not checked (partial run)",
        "rest: 1 mutants not checked (partial run)",
    ]


@pytest.mark.unit
def test_read_results_walks_mutmut_meta_files(tmp_path: Path) -> None:
    meta = tmp_path / "src" / "uirasu" / "domain" / "money.py.meta"
    meta.parent.mkdir(parents=True)
    meta.write_text(json.dumps({"exit_code_by_key": {"m1": 1, "m2": 0}}), encoding="utf-8")
    assert gate.read_results(tmp_path) == [(DOMAIN, "m1", 1), (DOMAIN, "m2", 0)]


@pytest.mark.unit
def test_report_lists_scores_and_every_survivor_with_its_diff() -> None:
    tallies = gate.tally([(DOMAIN, "m1", 1), (DOMAIN, "m2", 0), (REST, "r1", 5)])
    text = gate.report(tallies, {"m2": "- a\n+ b\n"})
    assert "| `domain` | 1 | 2 | 50.0% | 70% |" in text
    assert "| `rest` | 0 | 1 | 0.0% | 50% |" in text
    assert "**Gate:** failed: domain: 50.0% < 70%; rest: 0.0% < 50%" in text
    assert "### Undetected mutants (2)" in text
    assert "- `m2` (survived)" in text
    assert "```diff\n- a\n+ b\n```" in text
    assert "- `r1` (no tests)" in text
    clean = gate.report(gate.tally([(DOMAIN, "m1", 1)]))
    assert "None." in clean
    assert "| n/a |" in clean
    assert "**Gate:** passed" in clean


def _write_meta(root: Path, source: str, results: dict[str, int | None]) -> None:
    meta = root / f"{source}.meta"
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps({"exit_code_by_key": results}), encoding="utf-8")


@pytest.mark.unit
def test_main_writes_the_report_and_fails_below_the_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _write_meta(tmp_path / "mutants", DOMAIN, {"m1": 1, "m2": 0})
    assert gate.main([]) == 1
    assert "- `m2` (survived)" in (tmp_path / "mutation-report.md").read_text(encoding="utf-8")


@pytest.mark.unit
def test_main_adds_the_diff_of_each_survivor_from_its_source_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gate, "_diff", lambda mutant, source: f"- {source}\n+ {mutant}")
    _write_meta(tmp_path / "mutants", DOMAIN, {"m1": 1, "m2": 0})
    _write_meta(tmp_path / "mutants", REST, {"r1": 5})
    assert gate.main(["--with-diffs"]) == 1
    text = (tmp_path / "mutation-report.md").read_text(encoding="utf-8")
    assert f"```diff\n- {DOMAIN}\n+ m2\n```" in text
    assert f"```diff\n- {REST}\n+ r1\n```" in text
    assert "+ m1" not in text


@pytest.mark.unit
def test_main_passes_at_the_floor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    _write_meta(tmp_path / "mutants", DOMAIN, {f"m{i}": 1 if i < 7 else 0 for i in range(10)})
    assert gate.main([]) == 0
    assert "**Gate:** passed" in (tmp_path / "mutation-report.md").read_text(encoding="utf-8")


@pytest.mark.unit
def test_main_needs_mutmut_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert gate.main([]) == 2
    assert not (tmp_path / "mutation-report.md").exists()


@pytest.mark.unit
def test_main_takes_no_path_arguments() -> None:
    with pytest.raises(SystemExit):
        gate.main(["--report", "elsewhere.md"])


@pytest.mark.unit
def test_mutation_workflow_caps_virtual_memory_per_process() -> None:
    """The mutmut step bounds per-process virtual memory so loop mutants cannot OOM the runner."""
    workflow = (REPO_ROOT / ".github" / "workflows" / "mutation.yml").read_text(encoding="utf-8")
    step_match = re.search(
        r"- name: Run mutmut\n(?P<body>.*?)(?:\n\s*- name:|\Z)",
        workflow,
        flags=re.DOTALL,
    )
    assert step_match is not None, "Run mutmut step not found in .github/workflows/mutation.yml"
    body = step_match.group("body")

    cap_match = re.search(r"^[ \t]*ulimit[ \t]+-v[ \t]+(\d+)\b", body, flags=re.MULTILINE)
    assert cap_match is not None, "Run mutmut step must set a virtual memory cap with `ulimit -v`"
    mutmut_match = re.search(r"\bmutmut[ \t]+run\b", body)
    assert mutmut_match is not None
    assert cap_match.start() < mutmut_match.start()

    cap_kib = int(cap_match.group(1))
    # Must sit above mutmut's stats-collection VmPeak (~2.50 GiB) and keep 4 children under 16 GB.
    assert 3_000_000 <= cap_kib <= 3_500_000
