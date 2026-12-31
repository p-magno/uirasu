"""The offline demo end to end: plugins, Engine, Formatter, and TerminalPublisher (issue #27)."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import pytest

from uirasu.demo import DEFAULT_CONFIG, examples_folder, main, run_demo

pytestmark = pytest.mark.integration


def demo_output() -> str:
    out = io.StringIO()
    assert main(["--config", str(DEFAULT_CONFIG)], out=out) == 0
    return out.getvalue()


def block(output: str, header: str) -> str:
    start = output.index(header)
    return output[start : output.index("\n\n", start)]


def test_runs_offline_and_shows_every_path() -> None:
    output = demo_output()
    # Curated Resale Opportunity, first-party seller, personal Destination with the clean link.
    resale = block(output, "== publish terminal-1 -> personal-resale [resale_opportunity] ==")
    assert "Margem líquida estimada: R$ 65,00 (21,7% sobre a compra)" in resale
    assert resale.endswith("https://www.amazon.com.br/dp/B0EXAMPLE1")  # no tag, no utm
    # Self-referral guard: the public channel gets the demo Affiliate Link, the radar never does.
    public = block(output, "== publish terminal-2 -> public-hardware [promotion] ==")
    assert public.endswith("https://www.amazon.com.br/dp/B0EXAMPLE1?tag=demo-20")
    for line in output.splitlines():
        if "personal-resale" in line:
            radar = block(output, line)
            assert "tag=" not in radar
    assert "Vendedor verificado" in resale
    # Possible Price Bug: personal radar and, as a Great Deal, the general channel.
    for header in (
        "== publish terminal-3 -> personal-resale [possible_price_bug] ==",
        "== publish terminal-4 -> public-general [possible_price_bug] ==",
    ):
        bug = block(output, header)
        assert (
            "! Possível bug de preço: pode ser erro do anúncio, ou a loja pode cancelar e devolver "
            "o valor. Confira no site."
        ) in bug
        assert "Confira o vendedor antes de comprar." in bug  # unreported seller
    # caution seller: the resale alert is suppressed and reported.
    assert "resale opportunity for Mouse Logitech G203 not alerted (caution seller)" in output
    assert "Mouse Logitech G203" not in output.split("note:")[0]
    # Community signal: the water cooler reaches the general channel after two purchases.
    assert "== publish terminal-5 -> public-hardware [promotion] ==" in output
    assert "== publish terminal-6 -> public-general [promotion] ==" in output
    # Target price: the console goes straight to the general channel.
    assert "Console Example 1TB | R$ 1.400,00" in block(
        output, "== publish terminal-7 -> public-general [promotion] =="
    )
    # Phase 2: both publications of the water cooler are edited with the whole message.
    for header in (
        "== edit terminal-5 -> public-hardware ==",
        "== edit terminal-6 -> public-general ==",
    ):
        assert "- Resumo: water cooler de 240 mm" in block(output, header)


def test_the_demo_is_deterministic() -> None:
    first_run = demo_output()
    second_run = demo_output()
    assert first_run == second_run


def test_run_demo_returns_the_engine() -> None:
    engine = asyncio.run(run_demo(DEFAULT_CONFIG, io.StringIO()))
    assert len(engine.notes) == 1


def test_a_missing_configuration_folder_is_a_usage_error(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--config", str(tmp_path / "missing")], out=io.StringIO())
    assert caught.value.code == 2


def test_an_installed_package_uses_its_packaged_examples(tmp_path: Path) -> None:
    # In a clone the repository's config/examples wins; after `pip install` it does not exist,
    # and the copy shipped inside the package (uirasu/examples) is used.
    packaged = tmp_path / "uirasu" / "examples"
    assert examples_folder(tmp_path / "missing", packaged) == packaged
    assert examples_folder(tmp_path, packaged) == tmp_path
