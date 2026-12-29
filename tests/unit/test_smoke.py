"""Smoke and package-boundary tests for the uirasu package skeleton."""

from __future__ import annotations

import ast
import importlib
import os
import re
import subprocess
import sys
import tomllib
from importlib import metadata
from pathlib import Path

import pytest

import uirasu

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.unit
def test_package_exposes_version() -> None:
    """The package exports a non-empty version matching installed distribution metadata."""
    assert isinstance(uirasu.__version__, str)
    assert uirasu.__version__
    assert metadata.version("uirasu") == uirasu.__version__


@pytest.mark.unit
def test_entry_point_groups_declared() -> None:
    """The documented plugin entry_points groups are declared in pyproject.toml and the package."""
    assert uirasu.ENTRY_POINT_GROUPS == (
        "uirasu.sources",
        "uirasu.publishers",
        "uirasu.affiliators",
    )

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    entry_points = pyproject["project"]["entry-points"]
    assert tuple(entry_points.keys()) == uirasu.ENTRY_POINT_GROUPS


@pytest.mark.unit
@pytest.mark.parametrize(
    "module_name",
    [
        "uirasu.domain",
        "uirasu.ports",
        "uirasu.config",
        "uirasu.formatting",
        "uirasu.adapters",
    ],
)
def test_subpackages_importable(module_name: str) -> None:
    """All core subpackages defined in the v0.1.0 plan can be imported cleanly."""
    module = importlib.import_module(module_name)
    assert module.__name__ == module_name


@pytest.mark.unit
def test_mutmut_copies_every_repository_path_the_tests_read() -> None:
    """mutmut runs the tests from mutants/, which only holds what it is told to copy."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    copied = {entry.rstrip("/") for entry in pyproject["tool"]["mutmut"]["also_copy"]}
    # mutmut copies src, tests and pyproject.toml by itself; the read of .git is skipped without it.
    copied |= {"src", "tests", "pyproject.toml", ".git"}
    from_root = re.compile(r"""(?:\b(?:REPO_ROOT|ROOT|root)|parents\[2\]\)?)\s*/\s*["']([^"'/]+)""")
    read = {
        name
        for path in (REPO_ROOT / "tests").rglob("*.py")
        for name in from_root.findall(path.read_text(encoding="utf-8"))
    }

    assert {"schemas", "CHANGELOG.md"} <= read
    assert read <= copied, f"add to [tool.mutmut] also_copy: {sorted(read - copied)}"


@pytest.mark.unit
def test_domain_package_never_imports_pydantic() -> None:
    """ADR 0013 boundary: uirasu.domain stays stdlib-only and never imports pydantic."""
    domain_dir = Path(importlib.import_module("uirasu.domain").__file__ or "").parent
    for py_file in sorted(domain_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("pydantic"), (
                        f"Forbidden pydantic import in domain module: {py_file}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("pydantic"), (
                    f"Forbidden pydantic import in domain module: {py_file}"
                )


@pytest.mark.unit
@pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="mutmut itself collects them again")
def test_every_test_keeps_its_name_when_pytest_runs_again_in_one_process() -> None:
    """mutmut lists the tests in its first pytest run and asks for them by name in the next ones."""
    collect_twice = (
        "import pytest\n"
        "class Names:\n"
        "    def pytest_collection_finish(self, session):\n"
        "        self.seen = {item.nodeid for item in session.items}\n"
        "runs = [Names(), Names()]\n"
        "for run in runs:\n"
        "    args = ['--collect-only', '-qq', '-p', 'no:cacheprovider', 'tests']\n"
        "    assert pytest.main(args, plugins=[run]) == 0\n"
        "print(sorted(runs[0].seen - runs[1].seen))\n"
    )
    result = subprocess.run(  # noqa: S603 - fixed command
        [sys.executable, "-c", collect_twice],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == "[]"
