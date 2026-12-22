"""Every way the plugin bundle can be wrong stops with a clear error (issue #62, ADR 0022)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from uirasu.plugin.manifest import BUNDLE_ROOT, PluginError, load_bundle

MANIFEST = ".claude-plugin/plugin.json"
SERVERS = ".mcp.json"
SKILL = "skills/uirasu-deals/SKILL.md"


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    return Path(shutil.copytree(BUNDLE_ROOT, tmp_path / "bundle"))


def edit(root: Path, name: str, change: Callable[[dict[str, Any]], object]) -> None:
    data = json.loads((root / name).read_text("utf-8"))
    change(data)
    (root / name).write_text(json.dumps(data), encoding="utf-8")


def server(data: dict[str, Any]) -> dict[str, Any]:
    return data["mcpServers"]["uirasu"]


@pytest.mark.parametrize("field", ["name", "version", "description", "author", "metadata"])
def test_missing_manifest_field(bundle: Path, field: str) -> None:
    edit(bundle, MANIFEST, lambda data: data.pop(field))
    with pytest.raises(PluginError, match=rf"plugin\.json: {field}: Field required"):
        load_bundle(bundle)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.update(hooks="./hooks.json"), "hooks: Extra inputs"),
        (lambda d: d.update(version="9.9.9"), r"version 9\.9\.9 .* uirasu"),
        (lambda d: d.update(name="other"), "name"),
        (lambda d: d["metadata"].update(access="read-write"), r"metadata\.access"),
        (lambda d: d["metadata"]["tools"].append("publish_offer"), "publish_offer"),
        (lambda d: d["metadata"]["tools"].append("search_offers"), "exactly"),
        (lambda d: d["metadata"]["tools"].pop(), "exactly"),
        (lambda d: d.update(skills=["./../outside/"]), r"\.\."),
        (lambda d: d.update(skills=["/skills/"]), "start with"),
        (lambda d: d.update(skills=["./skills/other/"]), "does not exist"),
        (lambda d: d.update(skills=["./.claude-plugin/"]), "SKILL.md"),
        (lambda d: d.update(skills=[]), "skills"),
        (lambda d: d.update(mcpServers="./../.mcp.json"), r"\.\."),
        (lambda d: d.update(mcpServers="./.claude-plugin/plugin.json"), r"\.mcp\.json"),
    ],
)
def test_wrong_manifest(
    bundle: Path, change: Callable[[dict[str, Any]], object], message: str
) -> None:
    edit(bundle, MANIFEST, change)
    with pytest.raises(PluginError, match=message):
        load_bundle(bundle)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: server(d).update(command="bash"), "command"),
        (lambda d: server(d).update(command="python"), "command"),
        (lambda d: server(d).update(command="${UIRASU_PYTHON:-bash}"), "command"),
        (lambda d: server(d).update(args=["-m", "uirasu"]), "args"),
        (lambda d: server(d)["args"].append("--write"), "args"),
        (lambda d: server(d).update(type="http"), "type"),
        (lambda d: server(d).pop("type"), "type"),
        (lambda d: server(d).update(url="https://demo.example/mcp"), "url: Extra inputs"),
        (lambda d: d["mcpServers"].update(second=server(d)), "exactly one"),
        (lambda d: d.update(mcpServers={}), "exactly one"),
        (lambda d: d.update(mcpServers={"other": server(d)}), "exactly one"),
        (lambda d: d.update(inputs=[]), "inputs: Extra inputs"),
    ],
)
def test_wrong_server(
    bundle: Path, change: Callable[[dict[str, Any]], object], message: str
) -> None:
    edit(bundle, SERVERS, change)
    with pytest.raises(PluginError, match=message):
        load_bundle(bundle)


def test_env_is_refused_without_repeating_its_value(bundle: Path) -> None:
    edit(bundle, SERVERS, lambda d: server(d).update(env={"API_KEY": "synthetic-value"}))
    with pytest.raises(PluginError, match="env") as caught:
        load_bundle(bundle)
    assert "synthetic-value" not in str(caught.value)


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("---\nname", "name", "frontmatter"),
        ("\n---\n", "\n", "frontmatter"),
        ("name: uirasu-deals", "name: other", "name"),
        ("name: uirasu-deals", "name: uirasu-deals\nallowed-tools: Bash", "allowed-tools"),
        ("name: uirasu-deals", "name: uirasu-deals\nname: uirasu-deals", "repeated"),
        ("name: uirasu-deals", "name: uirasu-deals\n  - loose", "frontmatter"),
        ("`get_price_history(", "`get_history(", "get_price_history"),
    ],
)
def test_wrong_skill(bundle: Path, before: str, after: str, message: str) -> None:
    text = (bundle / SKILL).read_text("utf-8")
    assert before in text
    (bundle / SKILL).write_text(text.replace(before, after, 1), encoding="utf-8")
    with pytest.raises(PluginError, match=message):
        load_bundle(bundle)


@pytest.mark.parametrize("name", [MANIFEST, SERVERS, SKILL])
def test_missing_file(bundle: Path, name: str) -> None:
    (bundle / name).unlink()
    with pytest.raises(PluginError, match="missing"):
        load_bundle(bundle)


def test_extra_file_is_refused_because_clients_load_default_folders(bundle: Path) -> None:
    (bundle / "hooks").mkdir()
    (bundle / "hooks" / "hooks.json").write_text("{}")
    with pytest.raises(PluginError, match=r"unexpected.*hooks/hooks\.json"):
        load_bundle(bundle)


def test_link_out_of_the_bundle_is_refused(bundle: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    shutil.move(bundle / SKILL, outside)
    (bundle / SKILL).symlink_to(outside)
    with pytest.raises(PluginError, match="link"):
        load_bundle(bundle)


@pytest.mark.parametrize("text", ["{", "[]", '{"name": "a", "name": "b"}'])
def test_unreadable_json(bundle: Path, text: str) -> None:
    (bundle / MANIFEST).write_text(text, encoding="utf-8")
    with pytest.raises(PluginError, match=r"plugin\.json"):
        load_bundle(bundle)


def test_bytes_that_are_not_utf8(bundle: Path) -> None:
    (bundle / SERVERS).write_bytes(b"\xff\xfe")
    with pytest.raises(PluginError, match=r"\.mcp\.json"):
        load_bundle(bundle)
