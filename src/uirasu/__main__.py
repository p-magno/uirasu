"""``python -m uirasu run``: the runner (#57); ``python -m uirasu.demo`` is the offline demo."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from uirasu.app import runner


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments or arguments[0] != "run":
        sys.stderr.write("usage: python -m uirasu run --config DIR [--once] [--affiliator NAME]\n")
        return 2
    return runner.main(arguments[1:])


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
