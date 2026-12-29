"""Mutation testing gate (issue #13, quality pipeline piece 6).

Reads the per-file results that ``mutmut run`` leaves in ``mutants/**/*.py.meta``, computes the
mutation score of the domain core (``src/uirasu/domain``) and of the remaining modules, writes a
Markdown report listing every surviving mutant, and exits non-zero when a score is below its floor
(>= 70% domain, >= 50% everything else).

Score = detected / (detected + undetected), where detected = killed, timeout, caught by type check,
or crashed, and undetected = survived, no tests, or suspicious (every undetected mutant is listed
with its status). Skipped mutants are left out. The gate also fails when any mutant was not checked
or the run was interrupted (a partial run must never pass) and when the domain core has no
mutants at all. Undetected mutants must become tests or documented notes.

Usage, from the repository root after ``mutmut run``:
``python scripts/mutation_gate.py [--with-diffs]``. It reads ``mutants/`` and writes
``mutation-report.md`` in the current directory; both paths are fixed on purpose, so the script
never writes to a path taken from its arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

DOMAIN_PREFIX = "src/uirasu/domain/"
MUTANTS_DIR = Path("mutants")
REPORT_FILE = Path("mutation-report.md")
FLOORS: Mapping[str, float] = {"domain": 0.70, "rest": 0.50}

_DETECTED = {1, 3, 36, 37, -24, 24, 152, 255, -11, -9}
_UNDETECTED_STATUS = {0: "survived", 5: "no tests", 33: "no tests"}
_INCOMPLETE = {None, 2}  # not checked, interrupted by the user
_SKIPPED = 34


@dataclass
class Tally:
    """Detected and undetected mutants of one module group."""

    detected: int = 0
    undetected: int = 0
    incomplete: int = 0
    survivors: list[tuple[str, str]] = field(default_factory=list)  # (mutant, status)

    @property
    def total(self) -> int:
        return self.detected + self.undetected

    @property
    def score(self) -> float | None:
        return self.detected / self.total if self.total else None


def group_of(source_file: str) -> str:
    """``domain`` for files under ``src/uirasu/domain/``, otherwise ``rest``."""
    return "domain" if source_file.startswith(DOMAIN_PREFIX) else "rest"


def tally(results: Iterable[tuple[str, str, int | None]]) -> dict[str, Tally]:
    """Group ``(source_file, mutant_name, exit_code)`` results into domain and rest tallies."""
    tallies = {"domain": Tally(), "rest": Tally()}
    for source_file, mutant, exit_code in results:
        bucket = tallies[group_of(source_file)]
        if exit_code == _SKIPPED:
            continue
        if exit_code in _INCOMPLETE:
            bucket.incomplete += 1
        elif exit_code in _DETECTED:
            bucket.detected += 1
        else:
            bucket.undetected += 1
            bucket.survivors.append((mutant, _UNDETECTED_STATUS.get(exit_code, "suspicious")))
    return tallies


def failures(tallies: Mapping[str, Tally], floors: Mapping[str, float] = FLOORS) -> list[str]:
    """Human-readable reasons why the gate fails (empty list = pass)."""
    reasons = []
    if tallies["domain"].total == 0:
        reasons.append("domain: no mutants were scored")
    for group, floor in floors.items():
        t = tallies[group]
        if t.incomplete:
            reasons.append(f"{group}: {t.incomplete} mutants not checked (partial run)")
        if t.score is not None and t.score < floor:
            reasons.append(f"{group}: {t.score:.1%} < {floor:.0%}")
    return reasons


def read_results(mutants_dir: Path) -> list[tuple[str, str, int | None]]:
    """Collect ``(source_file, mutant_name, exit_code)`` from mutmut's ``*.py.meta`` files."""
    results = []
    for meta in sorted(mutants_dir.rglob("*.py.meta")):
        source_file = meta.relative_to(mutants_dir).as_posix().removesuffix(".meta")
        data = json.loads(meta.read_text(encoding="utf-8"))
        for mutant, exit_code in data.get("exit_code_by_key", {}).items():
            results.append((source_file, mutant, exit_code))
    return results


def report(tallies: Mapping[str, Tally], diffs: Mapping[str, str] | None = None) -> str:
    """Markdown summary: score per group against its floor, then every surviving mutant."""
    lines = ["## Mutation testing (mutmut)", "", "| Modules | Detected | Total | Score | Floor |"]
    lines.append("|---|---:|---:|---:|---:|")
    for group, floor in FLOORS.items():
        t = tallies[group]
        score = "n/a" if t.score is None else f"{t.score:.1%}"
        lines.append(f"| `{group}` | {t.detected} | {t.total} | {score} | {floor:.0%} |")
    reasons = failures(tallies)
    lines += ["", "**Gate:** " + ("passed" if not reasons else "failed: " + "; ".join(reasons))]
    survivors = [s for t in tallies.values() for s in t.survivors]
    lines += ["", f"### Undetected mutants ({len(survivors)})", ""]
    if not survivors:
        lines.append("None.")
    for mutant, status in survivors:
        lines.append(f"- `{mutant}` ({status})")
        if diffs and diffs.get(mutant):
            lines += ["", "```diff", diffs[mutant].rstrip(), "```", ""]
    return "\n".join(lines) + "\n"


def _diff(mutant: str, source_file: str) -> str:  # pragma: no cover - needs a real mutmut run
    # In this process, not one `mutmut show` per survivor: that took a third of the job (15 minutes
    # for 2,865 survivors). Imported here because only the mutation extra installs mutmut.
    from mutmut.mutation.diff_apply import get_diff_for_mutant

    try:
        return get_diff_for_mutant(mutant, path=source_file)
    except Exception as error:  # a diff that cannot be shown must not cost the score or the report
        return f"no diff: {error!r}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--with-diffs", action="store_true", help="add the diff of each survivor")
    args = parser.parse_args(argv)
    results = read_results(MUTANTS_DIR)
    if not results:
        print(f"No mutmut results found under {MUTANTS_DIR}/.", file=sys.stderr)
        return 2
    tallies = tally(results)
    diffs = None
    if args.with_diffs:
        source_of = {mutant: source_file for source_file, mutant, _ in results}
        diffs = {m: _diff(m, source_of[m]) for t in tallies.values() for m, _ in t.survivors}
    text = report(tallies, diffs)
    REPORT_FILE.write_text(text, encoding="utf-8")
    print(text)
    reasons = failures(tallies)
    for reason in reasons:
        print(f"Mutation score below floor: {reason}", file=sys.stderr)
    return 1 if reasons else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
