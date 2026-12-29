"""Join the parts of a split mutation run into one ``mutants/`` directory.

The Mutation workflow splits ``mutmut run`` into parts by the last digit of the mutant number. Every
part generates all the mutants but checks only its own, so its ``*.py.meta`` files hold ``None`` for
all the others. Joining keeps the one result each mutant has. A mutant that no part checked (a part
failed, ran out of time or never started) stays ``None``, and ``scripts/mutation_gate.py`` fails on
it, so an incomplete run never passes.

Usage, from the repository root: ``python scripts/mutation_merge.py``. It reads
``mutation-parts/<part>/`` (each one a copy of ``mutants/src``) and writes ``mutants/src/``; both
paths are fixed on purpose, so the script never writes to a path taken from its arguments.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

PARTS_DIR = Path("mutation-parts")
MERGED_DIR = Path("mutants/src")
_BY_MUTANT = ("durations_by_key", "estimated_durations_by_key")


def merge_meta(copies: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Join the copies of one ``*.py.meta`` file. Raises ``ValueError`` on a repeated mutant."""
    merged: dict[str, Any] = {}
    for copy in copies:
        merged = merged or {**copy, "exit_code_by_key": {}, **{name: {} for name in _BY_MUTANT}}
        results = merged["exit_code_by_key"]
        for mutant, exit_code in copy["exit_code_by_key"].items():
            if exit_code is not None and results.get(mutant) is not None:
                raise ValueError(f"{mutant} was checked by more than one part")
            if exit_code is not None or mutant not in results:
                results[mutant] = exit_code
        for name in _BY_MUTANT:
            merged[name].update(copy[name])
    return merged


def read_copies(paths: Iterable[Path]) -> list[dict[str, Any]]:
    """The readable copies. A part stopped while it was writing leaves a file cut short."""
    copies = []
    for path in paths:
        try:
            copies.append(json.loads(path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            print(f"{path} was cut short: its mutants count as not checked.", file=sys.stderr)
    return copies


def main() -> int:
    # download-artifact makes one folder per part, but none when a single part was uploaded.
    parts = sorted(p.parent for depth in ("", "*/") for p in PARTS_DIR.glob(f"{depth}uirasu"))
    if not parts:
        print(f"No part of the mutation run found under {PARTS_DIR}/.", file=sys.stderr)
        return 2
    merged = {}
    for meta in sorted({p.relative_to(part) for part in parts for p in part.rglob("*.py.meta")}):
        copies = read_copies(part / meta for part in parts if (part / meta).is_file())
        if not copies:
            raise ValueError(f"{meta}: no part has a readable result file")
        merged[meta] = merge_meta(copies)
    # The mutated sources are the same in every part; the gate reads them to show each survivor.
    for part in parts:
        shutil.copytree(part, MERGED_DIR, dirs_exist_ok=True)
    for meta, data in merged.items():
        (MERGED_DIR / meta).write_text(json.dumps(data), encoding="utf-8")
    results = [code for data in merged.values() for code in data["exit_code_by_key"].values()]
    print(f"{len(parts)} parts: {len(results)} mutants, {results.count(None)} not checked.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
