"""Offline Stage 2 command line (ADR 0019)."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from uirasu.ml.data import read_data


def _dataset(path: Path, kind: str = "dataset") -> Path:
    """Allow explicit private directories but keep the file inside the selected one."""
    directory = path.parent.resolve()
    resolved = path.resolve()
    if resolved.parent != directory or not resolved.is_file():
        raise ValueError(f"expected a regular {kind} file in the selected directory")
    return resolved


def _price(text: str) -> Decimal:
    try:
        price = Decimal(text)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"expected a decimal number, got {text!r}") from None
    if not price.is_finite() or price < 0:
        raise argparse.ArgumentTypeError(f"expected a price of zero or more, got {text!r}")
    return price


def _add_benchmark(action: argparse.ArgumentParser) -> None:
    """Rules, trained ML and LLM on the same titles (ADR 0008)."""
    synthetic = Path("data/synthetic")
    action.add_argument("--data", type=Path, default=synthetic / "niche_offers.jsonl")
    action.add_argument("--config", type=Path, default=Path("config/examples"))
    action.add_argument("--llm", choices=["off", "recorded", "live"], default="recorded")
    action.add_argument(
        "--recorded", type=Path, default=synthetic / "llm_niche_recorded.jsonl", metavar="FILE"
    )
    action.add_argument("--enrichment", type=Path, metavar="DIR", help="has enrichment.toml")
    action.add_argument("--record", type=Path, metavar="FILE", help="save the live answers")
    for name in ("--model-name", "--digest", "--quantization", "--machine"):
        action.add_argument(name, help="origin of the live answers, required by --record")
    for name in ("--price-input", "--price-output"):
        action.add_argument(name, type=_price, default=Decimal(0), help="USD per million tokens")
    action.add_argument("--update-doc", type=Path, metavar="FILE", help="rewrite its tables")
    action.add_argument("--json", action="store_true")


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
    _add_benchmark(sub.add_parser("benchmark"))
    args = parser.parse_args(argv)
    try:
        from uirasu.ml import model
    except ModuleNotFoundError as exc:
        if exc.name not in {"sklearn", "skops"}:
            raise
        parser.error('install the optional dependencies with pip install "uirasu[ml]"')
    try:
        if args.command == "benchmark":
            from uirasu.ml.benchmark import render

            recorded = _dataset(args.recorded, "recording") if args.llm == "recorded" else None
            document = _dataset(args.update_doc, "document") if args.update_doc else None
            rows = read_data(_dataset(args.data), "niche")
            print(render(args, rows, recorded, document))
            return
        rows = read_data(_dataset(args.data), args.task)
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
