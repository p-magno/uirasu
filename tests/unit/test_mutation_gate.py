"""Unit tests for the mutation testing gate script (scripts/mutation_gate.py, issue #13)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "mutation_gate", Path(__file__).resolve().parents[2] / "scripts" / "mutation_gate.py"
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
    assert tallies["domain"].survivors == ["m3"]
    assert tallies["rest"].survivors == ["r2"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("exit_code", "detected", "undetected"),
    [
        (1, 1, 0),  # killed
        (3, 1, 0),  # pytest internal error counts as a kill
        (36, 1, 0),  # timeout
        (37, 1, 0),  # caught by type check
        (-11, 1, 0),  # segfault
        (0, 0, 1),  # survived
        (5, 0, 1),  # no tests
        (33, 0, 1),  # no tests
        (99, 0, 1),  # unknown code: suspicious, never counted as a kill
        (None, 0, 0),  # not checked
        (34, 0, 0),  # skipped
        (2, 0, 0),  # interrupted
    ],
)
def test_exit_codes_map_to_detected_or_undetected(
    exit_code: int | None, detected: int, undetected: int
) -> None:
    t = gate.tally([(DOMAIN, "m", exit_code)])["domain"]
    assert (t.detected, t.undetected) == (detected, undetected)


@pytest.mark.unit
def test_floors_are_70_percent_domain_and_50_percent_rest() -> None:
    passing = gate.tally([(DOMAIN, f"d{i}", 1 if i < 7 else 0) for i in range(10)])
    assert gate.failures(passing) == []
    failing = gate.tally(
        [(DOMAIN, f"d{i}", 1 if i < 6 else 0) for i in range(10)]
        + [(REST, f"r{i}", 1 if i < 4 else 0) for i in range(10)]
    )
    assert gate.failures(failing) == ["domain: 60.0% < 70%", "rest: 40.0% < 50%"]


@pytest.mark.unit
def test_empty_group_does_not_fail_the_gate() -> None:
    tallies = gate.tally([(DOMAIN, "m1", 1)])
    assert tallies["rest"].score is None
    assert gate.failures(tallies) == []


@pytest.mark.unit
def test_read_results_walks_mutmut_meta_files(tmp_path: Path) -> None:
    meta = tmp_path / "src" / "uirasu" / "domain" / "money.py.meta"
    meta.parent.mkdir(parents=True)
    meta.write_text(json.dumps({"exit_code_by_key": {"m1": 1, "m2": 0}}), encoding="utf-8")
    assert gate.read_results(tmp_path) == [(DOMAIN, "m1", 1), (DOMAIN, "m2", 0)]


@pytest.mark.unit
def test_report_lists_scores_and_every_survivor_with_its_diff() -> None:
    tallies = gate.tally([(DOMAIN, "m1", 1), (DOMAIN, "m2", 0), (REST, "r1", 0)])
    text = gate.report(tallies, {"m2": "- a\n+ b\n"})
    assert "| `domain` | 1 | 2 | 50.0% | 70% |" in text
    assert "| `rest` | 0 | 1 | 0.0% | 50% |" in text
    assert "### Surviving mutants (2)" in text
    assert "```diff\n- a\n+ b\n```" in text
    assert "- `r1`" in text
    assert "None." in gate.report(gate.tally([(DOMAIN, "m1", 1)]))
    assert "| n/a |" in gate.report(gate.tally([(DOMAIN, "m1", 1)]))
