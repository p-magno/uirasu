"""Release notes and the tag check of the release workflow (issue #154)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "release_notes", Path(__file__).resolve().parents[2] / "scripts" / "release_notes.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
notes = importlib.util.module_from_spec(_SPEC)
sys.modules["release_notes"] = notes
_SPEC.loader.exec_module(notes)

pytestmark = pytest.mark.unit

CHANGELOG = """# Changelog

Intro text.

## [Unreleased]

### Added

- Something not released yet.

## [0.2.0] - 2027-01-10

### Added

- Feature two.

### Fixed

- Bug two.

## [0.1.0] - 2026-12-12

### Added

- Feature one.

[Unreleased]: https://github.com/p-magno/uirasu/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/p-magno/uirasu/releases/tag/v0.2.0
[0.1.0]: https://github.com/p-magno/uirasu/releases/tag/v0.1.0
"""


def test_a_middle_section_stops_at_the_next_version() -> None:
    assert notes.section(CHANGELOG, "0.2.0") == (
        "### Added\n\n- Feature two.\n\n### Fixed\n\n- Bug two."
    )


def test_the_last_section_leaves_out_the_link_references() -> None:
    assert notes.section(CHANGELOG, "0.1.0") == "### Added\n\n- Feature one."


@pytest.mark.parametrize("version", ["0.3.0", "0.2"])
def test_a_version_without_its_section_is_an_error(version: str) -> None:
    with pytest.raises(notes.ReleaseError, match="no CHANGELOG section"):
        notes.section(CHANGELOG, version)


def test_an_empty_section_is_an_error() -> None:
    with pytest.raises(notes.ReleaseError, match="empty"):
        notes.section("## [0.4.0] - 2027-02-01\n\n## [0.3.0] - 2027-01-01\n\n- x\n", "0.4.0")


def test_the_package_version_is_read_from_its_init() -> None:
    assert notes.package_version('"""Doc."""\n\n__version__ = "0.2.0"\n') == "0.2.0"
    with pytest.raises(notes.ReleaseError, match="__version__"):
        notes.package_version("VERSION = '1'\n")


@pytest.mark.parametrize(
    ("tag", "message"),
    [("0.2.0", "vX.Y.Z"), ("v0.2", "vX.Y.Z"), ("v0.2.0-rc1", "vX.Y.Z"), ("v0.3.0", "0.2.0")],
)
def test_the_tag_must_name_the_package_version(tag: str, message: str) -> None:
    with pytest.raises(notes.ReleaseError, match=message):
        notes.check_tag(tag, "0.2.0")


def write_repo(root: Path, version: str = "0.2.0") -> None:
    (root / "src" / "uirasu").mkdir(parents=True)
    (root / "src" / "uirasu" / "__init__.py").write_text(f'__version__ = "{version}"\n')
    (root / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")


def test_main_writes_the_notes_with_a_link_to_the_full_changelog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert notes.main(["v0.2.0"], root=tmp_path) == 0
    text = (tmp_path / "release-notes.md").read_text(encoding="utf-8")
    assert text.startswith("### Added\n\n- Feature two.")
    assert text.rstrip().endswith(
        "Full changelog: https://github.com/p-magno/uirasu/blob/v0.2.0/CHANGELOG.md"
    )


def test_main_refuses_a_tag_that_is_not_the_package_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_repo(tmp_path, version="0.1.0")
    monkeypatch.chdir(tmp_path)
    assert notes.main(["v0.2.0"], root=tmp_path) == 1
    assert "0.1.0" in capsys.readouterr().err
    assert not (tmp_path / "release-notes.md").exists()


def test_main_needs_exactly_one_tag(capsys: pytest.CaptureFixture[str]) -> None:
    assert notes.main([]) == 2
    assert "usage" in capsys.readouterr().err


def test_the_real_changelog_has_the_released_version() -> None:
    root = Path(__file__).resolve().parents[2]
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert notes.section(text, "0.1.0").startswith("### ")
