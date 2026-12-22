"""Read, validate and export the plugin bundle (ADRs 0001, 0013, 0022; issue #62).

``bundle/`` is a Claude Code plugin: ``.claude-plugin/plugin.json``, ``.mcp.json`` and
``skills/uirasu-deals/SKILL.md``. Clients ignore keys they do not know and load whatever they find
in default folders such as ``hooks/``, so this validator accepts one exact shape: these three files,
one local ``stdio`` server and three read-only tools. Everything else is a ``PluginError`` that
names the file and the key, and never repeats a refused value from ``env``.
"""

from __future__ import annotations

import json
import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
)

from uirasu import __version__

__all__ = [
    "BUNDLE_FILES",
    "BUNDLE_ROOT",
    "READ_ONLY_TOOLS",
    "Author",
    "Manifest",
    "Permissions",
    "PluginBundle",
    "PluginError",
    "Server",
    "ServerFile",
    "Skill",
    "export_bundle",
    "load_bundle",
    "resolve_inside",
]

BUNDLE_ROOT = Path(__file__).resolve().parent / "bundle"
MANIFEST_FILE = ".claude-plugin/plugin.json"
SERVER_FILE = ".mcp.json"
SKILL_FILE = "skills/uirasu-deals/SKILL.md"
BUNDLE_FILES = (MANIFEST_FILE, SERVER_FILE, SKILL_FILE)
SERVER_NAME = "uirasu"
SERVER_ARGS = (
    "-m",
    "uirasu.mcp",
    "--database",
    "${UIRASU_DATABASE}",
    "--config",
    "${UIRASU_CONFIG}",
)
READ_ONLY_TOOLS = ("search_offers", "get_price_history", "check_resale_margin")

_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
_FRONTMATTER_LINE = re.compile(r"([a-z][a-z_-]*): (\S.*)")

Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Model = TypeVar("Model", bound=BaseModel)


class PluginError(ValueError):
    """The plugin bundle is invalid or cannot be exported."""


def _only_known_tools(tools: tuple[str, ...]) -> tuple[str, ...]:
    if sorted(tools) != sorted(READ_ONLY_TOOLS):
        raise ValueError(f"must be exactly {list(READ_ONLY_TOOLS)}, got {list(tools)}")
    return tools


def _only_known_args(args: tuple[str, ...]) -> tuple[str, ...]:
    if args != SERVER_ARGS:
        raise ValueError(f"must be exactly {list(SERVER_ARGS)}")
    return args


def _empty_env(env: dict[str, str]) -> dict[str, str]:
    if env:
        raise ValueError("must stay empty: the server needs no secret and reads two user variables")
    return env


def _only_uirasu(servers: dict[str, Server]) -> dict[str, Server]:
    if list(servers) != [SERVER_NAME]:
        raise ValueError(f"must declare exactly one server, named {SERVER_NAME!r}")
    return servers


class _Strict(BaseModel):
    # Unknown keys are errors, and Pydantic never copies a refused value into its message.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Author(_Strict):
    name: Text


class Permissions(_Strict):
    """What the bundle may do. Clients do not read it; this validator enforces it."""

    access: Literal["read-only"]
    tools: Annotated[tuple[str, ...], AfterValidator(_only_known_tools)]


class Manifest(_Strict):
    name: Literal["uirasu"]
    version: Text
    description: Text
    author: Author
    repository: Text
    skills: Annotated[tuple[Text, ...], Field(min_length=1, max_length=1)]
    mcp_servers: Annotated[Text, Field(alias="mcpServers")]
    metadata: Permissions


class Server(_Strict):
    type: Literal["stdio"]
    # The Python with uirasu[mcp]: the user's UIRASU_PYTHON, or the one on PATH.
    command: Literal["${UIRASU_PYTHON:-python}"]
    args: Annotated[tuple[str, ...], AfterValidator(_only_known_args)]
    env: Annotated[dict[str, str], AfterValidator(_empty_env)] = Field(default_factory=dict)


class ServerFile(_Strict):
    servers: Annotated[dict[str, Server], AfterValidator(_only_uirasu), Field(alias="mcpServers")]


class _SkillHeader(_Strict):
    name: Literal["uirasu-deals"]
    # The Agent Skills limit; a longer description may be cut by a client.
    description: Annotated[Text, Field(max_length=1024)]


@dataclass(frozen=True, slots=True)
class Skill:
    name: str
    description: str
    body: str


@dataclass(frozen=True, slots=True)
class PluginBundle:
    """A bundle that passed every check."""

    manifest: Manifest
    server: Server
    skill: Skill
    skill_path: Path


def _parse(model: type[Model], data: object, name: str) -> Model:
    try:
        return model.model_validate(data)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(map(str, problem['loc'])) or 'document'}: {problem['msg']}"
            for problem in error.errors(include_input=False, include_url=False)
        )
        raise PluginError(f"{name}: {problems}") from None


def _read(root: Path, name: str) -> str:
    try:
        return (root / name).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise PluginError(
            f"{name}: cannot be read as UTF-8 text ({type(error).__name__})"
        ) from None


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("an object repeats a key")
    return data


def _read_json(root: Path, name: str) -> object:
    try:
        return json.loads(_read(root, name), object_pairs_hook=_unique_keys)
    except PluginError:
        raise
    except ValueError as error:
        raise PluginError(f"{name}: is not valid JSON ({error})") from None


def _check_files(root: Path) -> None:
    """Refuse links and any other file: clients also load folders the manifest never names."""
    found = set()
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise PluginError(f"{name}: a link may point out of the bundle")
        if not path.is_dir():
            found.add(name)
    missing = [name for name in BUNDLE_FILES if name not in found]
    if missing:
        raise PluginError(f"missing files: {', '.join(missing)}")
    extra = sorted(found - set(BUNDLE_FILES))
    if extra:
        raise PluginError(f"unexpected files: {', '.join(extra)}")


def resolve_inside(root: Path, text: str) -> Path:
    """Resolve a manifest path. It must start with ``./``, exist and stay inside ``root``."""
    if not text.startswith("./"):
        raise PluginError(f"{MANIFEST_FILE}: path {text!r} must start with './'")
    if ".." in re.split(r"[/\\]", text):
        raise PluginError(f"{MANIFEST_FILE}: path {text!r} must not contain '..'")
    base = root.resolve()
    path = (base / text).resolve()
    if not path.is_relative_to(base):
        raise PluginError(f"{MANIFEST_FILE}: path {text!r} leaves the bundle")
    if not path.exists():
        raise PluginError(f"{MANIFEST_FILE}: path {text!r} does not exist")
    return path


def _read_skill(root: Path) -> Skill:
    """Read ``key: value`` frontmatter lines, a YAML subset that needs no YAML parser."""
    parts = _FRONTMATTER.match(_read(root, SKILL_FILE))
    if parts is None:
        raise PluginError(f"{SKILL_FILE}: must start with frontmatter between '---' lines")
    header: dict[str, str] = {}
    for line in parts[1].splitlines():
        field = _FRONTMATTER_LINE.fullmatch(line)
        if field is None:
            raise PluginError(f"{SKILL_FILE}: frontmatter lines must be 'key: value'")
        if field[1] in header:
            raise PluginError(f"{SKILL_FILE}: frontmatter key {field[1]!r} is repeated")
        header[field[1]] = field[2]
    valid = _parse(_SkillHeader, header, SKILL_FILE)
    absent = [tool for tool in READ_ONLY_TOOLS if f"`{tool}(" not in parts[2]]
    if absent:
        raise PluginError(f"{SKILL_FILE}: does not explain {', '.join(absent)}")
    return Skill(valid.name, valid.description, parts[2])


def load_bundle(root: Path = BUNDLE_ROOT) -> PluginBundle:
    """Validate the whole bundle at ``root``, or raise ``PluginError`` at the first bad file."""
    _check_files(root)
    manifest = _parse(Manifest, _read_json(root, MANIFEST_FILE), MANIFEST_FILE)
    if manifest.version != __version__:
        raise PluginError(
            f"{MANIFEST_FILE}: version {manifest.version} differs from uirasu {__version__}"
        )
    skill_path = resolve_inside(root, manifest.skills[0]) / "SKILL.md"
    if skill_path != root.resolve() / SKILL_FILE:
        raise PluginError(f"{MANIFEST_FILE}: skills must point to the folder of {SKILL_FILE}")
    if resolve_inside(root, manifest.mcp_servers) != root.resolve() / SERVER_FILE:
        raise PluginError(f"{MANIFEST_FILE}: mcpServers must point to {SERVER_FILE}")
    servers = _parse(ServerFile, _read_json(root, SERVER_FILE), SERVER_FILE).servers
    return PluginBundle(manifest, servers[SERVER_NAME], _read_skill(root), skill_path)


def _copy_new(source: Path, out: Path, name: str, created: list[Path]) -> None:
    """Copy one file and record each folder and file made. Never replace an existing file."""
    target = out / name
    for folder in (*reversed(target.parent.parents), target.parent):
        if not folder.exists():
            folder.mkdir()
            created.append(folder)
    with source.open("rb") as reader, target.open("xb") as writer:
        created.append(target)
        shutil.copyfileobj(reader, writer)


def _remove(created: list[Path]) -> None:
    """Undo a failed export, newest first. A folder that holds anything else stays."""
    for path in reversed(created):
        with suppress(OSError):
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink()


def export_bundle(out: Path) -> PluginBundle:
    """Validate the packaged bundle and copy it to a new or empty folder, all or nothing."""
    load_bundle()
    created: list[Path] = []
    try:
        if out.exists() and not out.is_dir():
            raise PluginError(f"{out} is not a folder")
        if out.is_dir() and any(out.iterdir()):
            raise PluginError(f"{out} is not empty; choose a new folder")
        for name in BUNDLE_FILES:
            _copy_new(BUNDLE_ROOT / name, out, name, created)
    except OSError as error:
        _remove(created)
        raise PluginError(f"Cannot write to {out}: {error.strerror}") from None
    return load_bundle(out)
