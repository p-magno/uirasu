"""Plugin discovery through Python entry points (ADR 0001, ADR 0037).

Adapters, public or private, register one factory per name in the group of their port:

- ``uirasu.sources``: ``factory(source_id) -> Source``;
- ``uirasu.publishers``: ``factory() -> Publisher``;
- ``uirasu.affiliators``: ``factory() -> Affiliator``.

Each factory reads its own configuration, so the public TOML only names plugins. ``available``
lists the names installed in a group without running plugin code; ``load_*`` builds one adapter and
checks that it satisfies its port.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib.metadata import EntryPoint, entry_points

from uirasu.ports.affiliator import Affiliator
from uirasu.ports.publisher import Publisher
from uirasu.ports.source import Source

__all__ = [
    "AFFILIATORS",
    "PUBLISHERS",
    "SOURCES",
    "PluginError",
    "available",
    "load_affiliator",
    "load_publisher",
    "load_source",
]

SOURCES = "uirasu.sources"
PUBLISHERS = "uirasu.publishers"
AFFILIATORS = "uirasu.affiliators"


class PluginError(LookupError):
    """A plugin is missing, ambiguous, fails to load, or returns the wrong kind of object."""


def available(group: str) -> tuple[str, ...]:
    """The plugin names installed in ``group``, sorted, without running plugin code."""
    return tuple(sorted({ep.name for ep in entry_points(group=group)}))


def _factory(group: str, name: str) -> Callable[..., object]:
    found: list[EntryPoint] = [ep for ep in entry_points(group=group) if ep.name == name]
    if not found:
        raise PluginError(f"no plugin {name!r} in {group} (installed: {list(available(group))}).")
    if len({ep.value for ep in found}) > 1:
        raise PluginError(f"plugin {name!r} in {group} is registered by more than one package.")
    try:
        factory = found[0].load()
    except Exception as error:  # an import error inside a plugin, reported with its name
        raise PluginError(f"plugin {name!r} in {group} failed to load: {error}") from error
    if not callable(factory):
        raise PluginError(f"plugin {name!r} in {group} is not a factory.")
    return factory


def _build(group: str, name: str, *args: str) -> object:
    factory = _factory(group, name)
    try:
        return factory(*args)
    except Exception as error:  # a plugin's own failure, reported with its group and name
        raise PluginError(f"plugin {name!r} in {group} failed to build: {error}") from error


def _checked(adapter: object, port: type, group: str, name: str) -> object:
    if not isinstance(adapter, port):
        raise PluginError(
            f"plugin {name!r} in {group} returned {type(adapter).__name__}, "
            f"which is not a {port.__name__}."
        )
    return adapter


def load_source(name: str, source_id: str) -> Source:
    """Build the Source plugin ``name`` for the Source ``source_id``."""
    source = _checked(_build(SOURCES, name, source_id), Source, SOURCES, name)
    if source.id != source_id:  # type: ignore[attr-defined]
        raise PluginError(f"plugin {name!r} built Source {source.id!r}, not {source_id!r}.")  # type: ignore[attr-defined]
    return source  # type: ignore[return-value]


def load_publisher(name: str) -> Publisher:
    """Build the Publisher plugin ``name``."""
    return _checked(_build(PUBLISHERS, name), Publisher, PUBLISHERS, name)  # type: ignore[return-value]


def load_affiliator(name: str) -> Affiliator:
    """Build the Affiliator plugin ``name``."""
    return _checked(_build(AFFILIATORS, name), Affiliator, AFFILIATORS, name)  # type: ignore[return-value]
