"""Hypothesis properties of the plugin's least-privilege contract (issue #62, ADR 0022)."""

from __future__ import annotations

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from uirasu.plugin.manifest import (
    BUNDLE_ROOT,
    READ_ONLY_TOOLS,
    Permissions,
    PluginError,
    Server,
    resolve_inside,
)

pytestmark = pytest.mark.property
SERVER = json.loads((BUNDLE_ROOT / ".mcp.json").read_text("utf-8"))["mcpServers"]["uirasu"]
PARTS = st.lists(st.sampled_from(["..", ".", "skills", "uirasu-deals", "a b"]), max_size=6)


@given(PARTS, st.sampled_from(["./", "", "/", "../", "~/"]))
def test_a_path_resolves_inside_the_bundle_or_is_refused(parts: list[str], prefix: str) -> None:
    text = prefix + "/".join(parts)
    try:
        path = resolve_inside(BUNDLE_ROOT, text)
    except PluginError:
        return
    assert ".." not in parts
    assert path.exists()
    assert path.is_relative_to(BUNDLE_ROOT.resolve())


@given(st.lists(st.sampled_from([*READ_ONLY_TOOLS, "buy", "publish", ""]), max_size=5))
def test_only_the_three_read_only_tools_are_accepted(tools: list[str]) -> None:
    data = {"access": "read-only", "tools": tools}
    if sorted(tools) == sorted(READ_ONLY_TOOLS):
        assert Permissions.model_validate(data).tools == tuple(tools)
    else:
        with pytest.raises(ValidationError):
            Permissions.model_validate(data)


@given(st.dictionaries(st.text(min_size=1), st.text(), min_size=1))
def test_any_environment_entry_is_refused(env: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        Server.model_validate({**SERVER, "env": env})


@given(st.lists(st.text(), max_size=7))
def test_any_other_command_line_is_refused(args: list[str]) -> None:
    if args != SERVER["args"]:
        with pytest.raises(ValidationError):
            Server.model_validate({**SERVER, "args": args})
