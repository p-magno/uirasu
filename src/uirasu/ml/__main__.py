"""Offline Stage 2 command line (ADR 0019)."""

import argparse
import json
from pathlib import Path

from uirasu.ml.data import read_data


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m uirasu.ml")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("train", "evaluate"):
        action = sub.add_parser(command)
        action.add_argument("--task", choices=["niche", "comments"], required=True)
        action.add_argument("--data", type=Path, required=True)
        action.add_argument("--out" if command == "train" else "--model", type=Path, required=True)
        if command == "evaluate":
            action.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        from uirasu.ml import model
    except ImportError:
        parser.error('install the optional dependencies with pip install "uirasu[ml]"')
    try:
        rows = read_data(args.data, args.task)
        if args.command == "train":
            model.save(model.train(args.task, rows), args.task, args.out)
            return
        if args.task == "niche":
            classifier = model.TrainedNicheClassifier(args.model)
            report = model.evaluate(rows, lambda text: classifier.classify(text).niche)
        else:
            report = model.evaluate(rows, model.TrainedCommentSignalClassifier(args.model).classify)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=None if args.json else 2))


if __name__ == "__main__":
    main()
