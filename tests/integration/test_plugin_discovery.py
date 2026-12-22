"""Plugin discovery through entry points (issue #27, ADR 0037)."""

from __future__ import annotations

import asyncio
import importlib
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from uirasu.adapters.example_source import ExampleSource
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.plugins import (
    AFFILIATORS,
    PUBLISHERS,
    SOURCES,
    PluginError,
    available,
    load_affiliator,
    load_publisher,
    load_source,
)

pytestmark = pytest.mark.integration

PLUGIN_MODULE = textwrap.dedent(
    """
    from uirasu.domain.routing import AffiliateLink

    class PrivateAffiliator:
        async def affiliate(self, url, destination):
            return AffiliateLink(url.value + "?tag=mine-20", "private")

    def affiliator():
        return PrivateAffiliator()

    def not_a_publisher():
        return object()

    def wrong_source(source_id):
        from uirasu.adapters.example_source import ExampleSource
        return ExampleSource("another")

    def broken():
        raise RuntimeError("never built")

    NOT_CALLABLE = 42
    """
)

ENTRY_POINTS = textwrap.dedent(
    """
    [uirasu.affiliators]
    private = uirasu_private_plugin:affiliator
    broken = uirasu_private_plugin:broken

    [uirasu.publishers]
    not-a-publisher = uirasu_private_plugin:not_a_publisher
    not-callable = uirasu_private_plugin:NOT_CALLABLE
    terminal = uirasu_private_plugin:not_a_publisher

    [uirasu.sources]
    wrong-id = uirasu_private_plugin:wrong_source
    missing-module = uirasu_no_such_module:factory
    """
)


@pytest.fixture
def private_package(tmp_path: Path) -> Iterator[Path]:
    """An installed-looking package that registers plugins, like the private repository."""
    (tmp_path / "uirasu_private_plugin.py").write_text(PLUGIN_MODULE, encoding="utf-8")
    dist = tmp_path / "uirasu_private-0.0.1.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: uirasu-private\nVersion: 0.0.1\n", encoding="utf-8"
    )
    (dist / "entry_points.txt").write_text(ENTRY_POINTS, encoding="utf-8")
    sys.path.insert(0, str(tmp_path))
    importlib.invalidate_caches()
    try:
        yield tmp_path
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("uirasu_private_plugin", None)
        importlib.invalidate_caches()


def test_built_in_plugins_are_registered() -> None:
    assert "example" in available(SOURCES)
    assert "terminal" in available(PUBLISHERS)
    assert "example" in available(AFFILIATORS)
    assert isinstance(load_source("example", "example"), ExampleSource)
    assert isinstance(load_publisher("terminal"), TerminalPublisher)


def test_an_external_package_registers_an_affiliator(private_package: Path) -> None:
    assert "private" in available(AFFILIATORS)
    affiliator = load_affiliator("private")
    from uirasu.domain.url import CanonicalUrl

    link = asyncio.run(
        affiliator.affiliate(CanonicalUrl.parse("https://www.amazon.com.br/dp/B0X"), None)
    )
    assert link.url.endswith("?tag=mine-20")


@pytest.mark.usefixtures("private_package")
@pytest.mark.parametrize(
    ("load", "message"),
    [
        (lambda: load_publisher("nowhere"), "no plugin 'nowhere'"),
        (lambda: load_publisher("not-a-publisher"), "not a Publisher"),
        (lambda: load_publisher("not-callable"), "not a factory"),
        (lambda: load_publisher("terminal"), "more than one package"),
        (lambda: load_source("wrong-id", "example"), "built Source 'another'"),
        (lambda: load_source("missing-module", "example"), "failed to load"),
        (lambda: load_affiliator("broken"), "'broken' in uirasu.affiliators failed to build"),
    ],
)
def test_plugin_errors_name_the_group_and_plugin(load: object, message: str) -> None:
    with pytest.raises(PluginError, match=message):
        load()  # type: ignore[operator]
