"""MkDocs hooks: root-level documents, the ADR list, and the DORA report, without duplication.

- Root documents (``GLOSSARY.md``, ``SECURITY.md``, ``CHANGELOG.md``, ``AI-USAGE.md``) are published
  from the repository root, so the site never holds a stale copy.
- Every ``docs/adr/NNNN-*.md`` is added to the navigation after ``adr/index.md``, titled by its own
  heading, and listed in the index table with its date and status, so a new ADR needs no edit here.
- ``metrics/dora.md`` shows ``dora-report.md`` when the build workflow generated it with
  ``scripts/dora.py`` (ADR 0012, publishing path k3); otherwise its stub explains how to get it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, NamedTuple

REPO_ROOT = Path(__file__).resolve().parent.parent
ADR_DIR = REPO_ROOT / "docs" / "adr"
ADR_SECTION = "Architecture Decisions"
ADR_TABLE_MARKER = "<!-- adr-table -->"

ROOT_DOC_MAP: dict[str, str] = {
    "glossary.md": "GLOSSARY.md",
    "security.md": "SECURITY.md",
    "changelog.md": "CHANGELOG.md",
    "ai-usage.md": "AI-USAGE.md",
}
GENERATED_DOC_MAP: dict[str, str] = {"metrics/dora.md": "dora-report.md"}

LINK_REWRITES: tuple[tuple[str, str], ...] = (
    ("](docs/adr/", "](adr/"),
    ("](./docs/adr/", "](adr/"),
    ("](GLOSSARY.md)", "](glossary.md)"),
    ("](./GLOSSARY.md)", "](glossary.md)"),
)

_TITLE = re.compile(r"^# (\d{4})\. (.+)$", re.MULTILINE)
_FIELD = re.compile(r"^- \*\*(Date|Status):\*\* (.+)$", re.MULTILINE)


class Adr(NamedTuple):
    number: str
    file: str
    title: str
    date: str
    status: str


def adrs(directory: Path = ADR_DIR) -> list[Adr]:
    """Every ``NNNN-*.md`` record of ``directory``, in number order."""
    found = []
    for path in sorted(directory.glob("[0-9][0-9][0-9][0-9]-*.md")):
        text = path.read_text(encoding="utf-8")
        title = _TITLE.search(text)
        fields = dict(_FIELD.findall(text))
        found.append(
            Adr(
                number=path.name[:4],
                file=path.name,
                title=title.group(2).strip() if title else path.stem,
                date=fields.get("Date", "").strip(),
                status=fields.get("Status", "").strip(),
            )
        )
    return found


def on_config(config: Any) -> Any:
    """Append every ADR to the navigation section that holds ``adr/index.md``."""
    for entry in config["nav"] or []:
        if isinstance(entry, dict) and ADR_SECTION in entry:
            section = entry[ADR_SECTION]
            section[:] = [
                item for item in section if not (isinstance(item, dict) and _is_adr(item))
            ]
            section.extend({f"{a.number} — {a.title}": f"adr/{a.file}"} for a in adrs())
    return config


def _is_adr(item: dict[str, Any]) -> bool:
    return any(str(target).startswith("adr/0") for target in item.values())


def adr_table(records: list[Adr]) -> str:
    rows = [
        "| ADR | Decision | Date | Status |",
        "| --- | --- | --- | --- |",
        *(f"| [{a.number}]({a.file}) | {a.title} | {a.date} | {a.status} |" for a in records),
    ]
    return "\n".join(rows)


def on_page_markdown(
    markdown: str,
    page: Any,
    config: Any,
    files: Any,
) -> str:
    """Root documents, the generated DORA report, and the ADR table."""
    src_uri = page.file.src_uri
    if src_uri == "adr/index.md":
        return markdown.replace(ADR_TABLE_MARKER, adr_table(adrs()))
    generated = GENERATED_DOC_MAP.get(src_uri)
    if generated is not None:
        report = REPO_ROOT / generated
        return report.read_text(encoding="utf-8") if report.is_file() else markdown
    root_filename = ROOT_DOC_MAP.get(src_uri)
    if root_filename is None:
        return markdown
    content = (REPO_ROOT / root_filename).read_text(encoding="utf-8")
    for old, new in LINK_REWRITES:
        content = content.replace(old, new)
    return content
