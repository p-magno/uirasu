"""MkDocs hooks for publishing root-level Markdown documents without duplication."""

from __future__ import annotations

from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

ROOT_DOC_MAP: dict[str, str] = {
    "glossary.md": "GLOSSARY.md",
    "security.md": "SECURITY.md",
    "changelog.md": "CHANGELOG.md",
    "ai-usage.md": "AI-USAGE.md",
}

LINK_REWRITES: tuple[tuple[str, str], ...] = (
    ("](docs/adr/", "](adr/"),
    ("](./docs/adr/", "](adr/"),
    ("](GLOSSARY.md)", "](glossary.md)"),
    ("](./GLOSSARY.md)", "](glossary.md)"),
)


def on_page_markdown(
    markdown: str,
    page: Any,
    config: Any,
    files: Any,
) -> str:
    """Replace root-doc stub pages with the canonical repository-root Markdown."""
    src_uri = page.file.src_uri
    root_filename = ROOT_DOC_MAP.get(src_uri)
    if root_filename is None:
        return markdown

    content = (REPO_ROOT / root_filename).read_text(encoding="utf-8")
    for old, new in LINK_REWRITES:
        content = content.replace(old, new)
    return content
