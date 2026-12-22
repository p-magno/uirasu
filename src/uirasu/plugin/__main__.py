"""``python -m uirasu.plugin validate`` and ``export --out FOLDER`` (issue #62)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from uirasu.plugin.manifest import BUNDLE_ROOT, PluginError, export_bundle, load_bundle


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m uirasu.plugin", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="check the plugin shipped with this package")
    export = commands.add_parser("export", help="copy the plugin to a new or empty folder")
    export.add_argument("--out", type=Path, required=True, metavar="FOLDER")
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            bundle = export_bundle(args.out)
            place = f"exported to {args.out}"
        else:
            bundle = load_bundle(BUNDLE_ROOT)
            place = "is valid"
    except PluginError as error:
        sys.stderr.write(f"error: {error}\n")
        return 1
    tools = ", ".join(bundle.manifest.metadata.tools)
    print(f"{bundle.manifest.name} {bundle.manifest.version} {place} (read-only: {tools})")
    return 0


if __name__ == "__main__":  # pragma: no cover - the tests call main() directly
    raise SystemExit(main())
