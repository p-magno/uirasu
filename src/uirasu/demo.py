"""Offline demo: ``python -m uirasu.demo`` (ADR 0010).

Runs the sample configuration (``config/examples`` of a repository checkout, or ``--config``)
through the Engine with the ``example`` Source, the ``terminal`` Publisher, and the ``example``
Affiliator, all loaded as plugins, with no credentials and no network. It shows a curated Resale
Opportunity, a Possible Price Bug, a Resale Opportunity suppressed for a ``caution`` seller, an
``unreported`` seller reminder, a Great Deal confirmed by comments, a target price, public links
with the demo affiliate tag while the personal radar keeps the clean link, and a Phase 2 edit.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from uirasu.adapters.example_source import START as EXAMPLE_START
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.app.engine import Engine
from uirasu.config.loader import load_config
from uirasu.plugins import load_affiliator, load_publisher, load_source

__all__ = ["DEFAULT_CONFIG", "examples_folder", "main", "run_demo"]


def examples_folder(repository: Path, packaged: Path) -> Path:
    """The sample configuration: the repository's ``config/examples`` in a clone, otherwise the
    copy shipped inside the installed package (``uirasu/examples``)."""
    return repository if repository.is_dir() else packaged


DEFAULT_CONFIG = examples_folder(
    Path(__file__).resolve().parents[2] / "config" / "examples",
    Path(__file__).resolve().parent / "examples",
)

_SUMMARY = "Resumo: water cooler de 240 mm com fans ARGB; bom para processadores de até 200 W."


async def run_demo(config_dir: Path, out: TextIO) -> Engine:
    """Run the demo and return the Engine (its notes say what was not published)."""
    config = load_config(config_dir)
    with contextlib.redirect_stdout(out):  # the terminal plugin writes to the current stdout
        publisher = load_publisher("terminal")
    # The scripted posts carry fixed dates: the demo runs on that timeline, not the wall clock,
    # so its alerts are never shown as stale (ADR 0088).
    timeline = [EXAMPLE_START]
    engine = Engine(
        config,
        {"terminal": publisher},
        InMemoryOfferRepository(),
        affiliator=load_affiliator("example"),
        clock=lambda: timeline[0],
    )
    source = load_source("example", "example")
    async for event in source.events():
        timeline[0] = max(timeline[0], event.posted_at)
        await engine.handle(event)
    await engine.add_details("example", "4", (_SUMMARY,))
    for note in engine.notes:
        out.write(f"note: {note}\n")
    return engine


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(prog="python -m uirasu.demo", description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="configuration folder")
    args = parser.parse_args(argv)
    if not args.config.is_dir():
        parser.error(f"configuration folder {args.config} not found; pass --config")
    asyncio.run(run_demo(args.config, out if out is not None else sys.stdout))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
