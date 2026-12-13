"""Release notes and the tag check of the release workflow (issue #154).

``python scripts/release_notes.py vX.Y.Z``, run from the repository root, checks that the tag
names the package version (``__version__`` in ``src/uirasu/__init__.py``) and writes
``release-notes.md`` there (a fixed path on purpose) with that version's section of
``CHANGELOG.md`` and a link to the full changelog at the tag. It exits with 1, writing nothing,
when the tag and the version differ or the CHANGELOG has no section (or an empty one) for the
version; with 2 on bad usage.

Releasing, step by step (also on the documentation site):

1. bump ``__version__``, and move the ``[Unreleased]`` entries of ``CHANGELOG.md`` into
   ``## [X.Y.Z] - YYYY-MM-DD`` with its link at the bottom, in a pull request;
2. merge it, then tag the merge commit on ``main`` and push the tag:
   ``git tag -a vX.Y.Z -m "uirasu vX.Y.Z" && git push origin vX.Y.Z``;
3. ``.github/workflows/release.yml`` checks, builds, smoke-tests, and publishes the release.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Sequence
from pathlib import Path

NOTES_FILE = Path("release-notes.md")
REPOSITORY_URL = "https://github.com/p-magno/uirasu"

_TAG = re.compile(r"v(\d+\.\d+\.\d+)")
_VERSION = re.compile(r'^__version__ = "([^"]+)"$', re.MULTILINE)
_LINK_REFERENCE = re.compile(r"^\[[^\]]+\]: https?://\S+$")


class ReleaseError(ValueError):
    """The tag, the package version, or the CHANGELOG are not ready for a release."""


def package_version(init_text: str) -> str:
    match = _VERSION.search(init_text)
    if match is None:
        raise ReleaseError("src/uirasu/__init__.py has no __version__ line.")
    return match.group(1)


def check_tag(tag: str, version: str) -> None:
    match = _TAG.fullmatch(tag)
    if match is None:
        raise ReleaseError(f"the tag must look like vX.Y.Z, got {tag!r}.")
    if match.group(1) != version:
        raise ReleaseError(f"the tag {tag} does not name the package version {version}.")


def section(changelog: str, version: str) -> str:
    """The body of ``## [version]`` in ``changelog``, without the link references."""
    lines = changelog.splitlines()
    heading = f"## [{version}]"
    start = next(
        (i for i, line in enumerate(lines) if line == heading or line.startswith(heading + " ")),
        None,
    )
    if start is None:
        raise ReleaseError(f"there is no CHANGELOG section for {version}.")
    body = []
    for line in lines[start + 1 :]:
        if line.startswith("## ["):
            break
        if not _LINK_REFERENCE.match(line):
            body.append(line)
    text = "\n".join(body).strip()
    if not text:
        raise ReleaseError(f"the CHANGELOG section for {version} is empty.")
    return text


def main(argv: Sequence[str] | None = None, *, root: Path | None = None) -> int:
    """Check the tag and write the notes; ``root`` is the repository (the current directory)."""
    root = Path.cwd() if root is None else root
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 1:
        sys.stderr.write("usage: python scripts/release_notes.py vX.Y.Z\n")
        return 2
    tag = arguments[0]
    try:
        version = package_version((root / "src" / "uirasu" / "__init__.py").read_text("utf-8"))
        check_tag(tag, version)
        body = section((root / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    except ReleaseError as error:
        sys.stderr.write(f"release refused: {error}\n")
        return 1
    footer = f"Full changelog: {REPOSITORY_URL}/blob/{tag}/CHANGELOG.md"
    NOTES_FILE.write_text(f"{body}\n\n{footer}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
