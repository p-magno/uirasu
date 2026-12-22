"""Hand-made defects in the plugin bundle and in its validator (issue #62, ADR 0022)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import test_domain_sabotage as harness

from uirasu.plugin.manifest import BUNDLE_ROOT, PluginError, load_bundle

pytestmark = harness.pytestmark
CODE = "src/uirasu/plugin/manifest.py"
SKILL = "src/uirasu/plugin/bundle/skills/uirasu-deals/SKILL.md"
SCHEMAS = (
    "tests/test_plugin_bundle.py::test_skill_cites_only_arguments_fields_and_states_in_the_schemas"
)
GUARDS = "tests/unit/test_plugin_manifest.py"
MANIFEST = ".claude-plugin/plugin.json"

BUNDLE_DEFECTS = {
    "one more tool": (MANIFEST, '"check_resale_margin"', '"check_resale_margin", "buy_offer"'),
    "write access": (MANIFEST, '"read-only"', '"read-write"'),
    "path out of the bundle": (MANIFEST, '"./skills/', '"./../skills/'),
    "another version": (MANIFEST, '"version": "', '"version": "9'),
    "another command": (".mcp.json", ":-python}", ":-bash}"),
    "network server": (".mcp.json", '"stdio"', '"http"'),
    "secret in env": (".mcp.json", '"type"', '"env": {"API_KEY": "synthetic"}, "type"'),
    "tool the server lacks": ("skills/uirasu-deals/SKILL.md", "`search_offers(", "`find("),
}


@pytest.mark.parametrize("defect", BUNDLE_DEFECTS.values(), ids=BUNDLE_DEFECTS.keys())
def test_bundle_defect_is_caught(defect: tuple[str, str, str], tmp_path: Path) -> None:
    name, before, after = defect
    root = Path(shutil.copytree(BUNDLE_ROOT, tmp_path / "bundle"))
    load_bundle(root)
    text = (root / name).read_text("utf-8")
    assert text.count(before) == 1, f"catalog out of date: {before!r}"
    (root / name).write_text(text.replace(before, after), encoding="utf-8")
    with pytest.raises(PluginError):
        load_bundle(root)


CODE_DEFECTS = (
    harness.Defect("skill cites an old argument", SKILL, "purchase_price,", "price,", (SCHEMAS,)),
    harness.Defect("skill cites an old field", SKILL, "`last_at`", "`last_date`", (SCHEMAS,)),
    harness.Defect("skill cites an old state", SKILL, "`missing`", "`unknown`", (SCHEMAS,)),
    harness.Defect(
        "failed export leaves files behind",
        CODE,
        "for path in reversed(created):",
        "for path in ():",
        ("tests/test_plugin_bundle.py::test_failed_export_removes_only_what_it_created",),
    ),
    harness.Defect(
        "version is not compared", CODE, "manifest.version != __version__", "False", (GUARDS,)
    ),
    harness.Defect("tools are not compared", CODE, "if sorted(tools) != ", "if [] != ", (GUARDS,)),
    harness.Defect("env is accepted", CODE, "    if env:", "    if False:", (GUARDS,)),
    harness.Defect("links are followed", CODE, "path.is_symlink()", "False", (GUARDS,)),
    harness.Defect("extra files are accepted", CODE, "if extra:", "if False:", (GUARDS,)),
    harness.Defect(
        "export overwrites a folder",
        CODE,
        "any(out.iterdir())",
        "False",
        ("tests/test_plugin_bundle.py::test_export_refuses_a_folder_with_content",),
    ),
)


@pytest.mark.parametrize("defect", CODE_DEFECTS, ids=lambda d: d.name)
def test_validator_defect_is_caught(defect: harness.Defect, tmp_path: Path) -> None:
    harness.test_defect_is_caught(defect, tmp_path)
