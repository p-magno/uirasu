"""Rules, trained ML and LLM on the same held-out titles (ADRs 0008, 0019, 0020)."""

import argparse
import asyncio
import json
import random
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from math import ceil
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory
from typing import TypedDict

from uirasu.config.enrichment import ENRICHMENT_FILE, load_enrichment
from uirasu.config.loader import load_config
from uirasu.domain.niche import UNCATEGORIZED
from uirasu.ml import model
from uirasu.ml.benchmark_llm import Answer, Origin, read_recording, request_facts, run_live
from uirasu.ml.data import Sample
from uirasu.ml.metrics import Scores, metrics

INVALID = "(invalid)"  # not a valid Niche id, so it never equals a true label
SEED = 45
REPETITIONS = 1000


@dataclass(frozen=True, slots=True)
class Prices:
    """USD per million tokens. A local model has no API price."""

    input: Decimal = Decimal(0)
    output: Decimal = Decimal(0)


class Details(TypedDict):
    """Per-class scores without their own macro F1, which would count ``INVALID`` as a class."""

    labels: list[str]
    matrix: list[list[int]]
    classes: dict[str, dict[str, float]]


@dataclass(frozen=True, slots=True)
class Stage:
    macro_f1: float
    macro_f1_ci95: tuple[float, float]
    macro_precision: float
    macro_recall: float
    scores: Details
    p50_ms: float
    p95_ms: float
    failures: dict[str, int]
    mean_input_tokens: Decimal
    mean_output_tokens: Decimal
    titles_without_token_count: int
    cost_per_thousand_usd: Decimal


@dataclass(frozen=True, slots=True)
class Report:
    titles: int
    families: int
    niches: tuple[str, ...]
    seed: int
    repetitions: int
    prices: Prices
    measured_on: str
    stages: dict[str, Stage]
    llm_origin: Origin | None

    def to_json(self) -> str:
        data = asdict(self)
        data["llm_origin"] = self.llm_origin and self.llm_origin.model_dump(mode="json")
        return json.dumps(data, default=str)


def _macro(scores: Scores, niches: Sequence[str], name: str) -> float:
    """Average over the shared Niches only, so an invalid answer adds no class of its own."""
    return fmean(scores["classes"][niche][name] for niche in niches)


def _interval(
    rows: Sequence[Sample], predicted: Sequence[str], niches: Sequence[str]
) -> tuple[float, float]:
    """95% percentile bootstrap: redraw whole families inside each Niche."""
    families: dict[str, dict[str, list[tuple[str, str]]]] = {}
    for row, guess in zip(rows, predicted, strict=True):
        families.setdefault(row.label, {}).setdefault(row.group, []).append((row.label, guess))
    draw = random.Random(SEED)  # noqa: S311 - resampling with a fixed seed, not security
    scores = []
    for _ in range(REPETITIONS):
        pairs = [
            pair
            for label in sorted(families)
            for family in draw.choices(list(families[label].values()), k=len(families[label]))
            for pair in family
        ]
        truth, guesses = zip(*pairs, strict=True)
        scores.append(_macro(metrics(truth, guesses), niches, "f1-score"))
    scores.sort()
    return scores[ceil(REPETITIONS * 0.025) - 1], scores[ceil(REPETITIONS * 0.975) - 1]


def _stage(
    rows: Sequence[Sample],
    predicted: Sequence[str],
    niches: Sequence[str],
    latencies: tuple[float, float],
    answers: Sequence[Answer] = (),
    prices: Prices | None = None,
) -> Stage:
    scores = metrics([r.label for r in rows], predicted)
    prices = prices or Prices()
    counted = [
        (a.input_tokens, a.output_tokens)
        for a in answers
        if a.input_tokens is not None and a.output_tokens is not None
    ]
    sent = Decimal(sum(i for i, _ in counted)) / (len(counted) or 1)
    received = Decimal(sum(o for _, o in counted)) / (len(counted) or 1)
    return Stage(
        macro_f1=_macro(scores, niches, "f1-score"),
        macro_f1_ci95=_interval(rows, predicted, niches),
        macro_precision=_macro(scores, niches, "precision"),
        macro_recall=_macro(scores, niches, "recall"),
        scores=Details(labels=scores["labels"], matrix=scores["matrix"], classes=scores["classes"]),
        p50_ms=latencies[0],
        p95_ms=latencies[1],
        failures=dict(sorted(Counter(a.failure for a in answers if a.failure).items())),
        mean_input_tokens=sent,
        mean_output_tokens=received,
        titles_without_token_count=len(answers) - len(counted),
        # A thousand Offers at a price per million tokens.
        cost_per_thousand_usd=(sent * prices.input + received * prices.output) / 1000,
    )


def _local(
    rows: Sequence[Sample], test: Sequence[Sample], niches: Sequence[str], classify: Callable
) -> Stage:
    timed = model.evaluate(rows, classify)
    predicted = [classify(r.text) for r in test]
    return _stage(test, predicted, niches, (timed["p50_ms"], timed["p95_ms"]))


def _trained(rows: Sequence[Sample]) -> model.TrainedNicheClassifier:
    """Fit on the training families and reload the file, as a deployment would."""
    with TemporaryDirectory() as folder:
        path = Path(folder) / "niche.skops"
        model.save(model.train("niche", rows), "niche", path)
        return model.TrainedNicheClassifier(path)


def _llm(
    test: Sequence[Sample], niches: Sequence[str], answers: Sequence[Answer], prices: Prices
) -> Stage:
    """Abstaining means ``uncategorized``. A failure is a wrong answer for every true Niche."""
    predicted = [INVALID if a.failure else a.niche or UNCATEGORIZED for a in answers]
    times = sorted(a.latency_ms for a in answers)
    p50, p95 = (times[ceil(len(times) * share) - 1] for share in (0.5, 0.95))
    return _stage(test, predicted, niches, (p50, p95), answers, prices)


def _answers(
    args: argparse.Namespace, test: Sequence[Sample], ids: Sequence[str], recorded: Path | None
) -> tuple[Origin, list[Answer]]:
    if recorded is not None:
        return read_recording(recorded, test, ids)
    if args.enrichment is None:
        raise ValueError(f"--llm live needs --enrichment, the directory of {ENRICHMENT_FILE}")
    settings = load_enrichment(args.enrichment)
    if not settings.enabled:
        raise ValueError(f"{ENRICHMENT_FILE}: set enabled = true to call the provider")
    described = (args.model_name, args.digest, args.quantization, args.machine)
    if args.record and not all(described):
        raise ValueError("--record needs --model-name, --digest, --quantization and --machine")
    name, digest, quantization, machine = (text or "not stated" for text in described)
    origin = Origin(
        model=name,
        tag=settings.model,
        digest=digest,
        quantization=quantization,
        machine=machine,
        date=datetime.now(UTC).date().isoformat(),
        timeout_seconds=settings.timeout_seconds,
        request=request_facts(ids),
    )
    return origin, asyncio.run(run_live(test, settings, origin, args.record))


def run(args: argparse.Namespace, rows: Sequence[Sample], recorded: Path | None) -> Report:
    """Score every stage on the ``test`` titles with one list of Niches.

    ``recorded`` is the checked path of the recording, given only in the ``recorded`` mode.
    """
    if args.record and args.llm != "live":
        raise ValueError("--record only works with --llm live")
    config = load_config(args.config)
    ids = tuple(n.id for n in config.niches)
    niches = tuple(sorted({*ids, UNCATEGORIZED}))
    for split in ("train", "test"):
        different = {r.label for r in rows if r.split == split} ^ set(niches)
        if different:
            raise ValueError(
                f"niches.toml and the {split} labels must have the same niches: {sorted(different)}"
            )
    test = [r for r in rows if r.split == "test"]
    prices = Prices(args.price_input, args.price_output)
    origin, answers = (None, []) if args.llm == "off" else _answers(args, test, ids, recorded)
    rules, trained = config.niche_classifier(), _trained(rows)
    stages = {
        "rules": _local(rows, test, niches, lambda text: rules.classify(text).niche),
        "ml": _local(rows, test, niches, lambda text: trained.classify(text).niche),
    }
    if answers:
        stages["llm"] = _llm(test, niches, answers, prices)
    return Report(
        titles=len(test),
        families=len({r.group for r in test}),
        niches=niches,
        seed=SEED,
        repetitions=REPETITIONS,
        prices=prices,
        measured_on=datetime.now(UTC).date().isoformat(),
        stages=stages,
        llm_origin=origin,
    )


NAMES = {"rules": "Stage 1, TOML rules", "ml": "Stage 2, trained ML", "llm": "Stage 3, LLM"}


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def _failures(stage: Stage) -> str:
    kinds = ", ".join(f"`{kind}` {count}" for kind, count in stage.failures.items())
    return f"{sum(stage.failures.values())} ({kinds})" if kinds else "0"


def _predictions(stage: Stage, niche: str) -> str:
    labels = stage.scores["labels"]
    counts = zip(labels, stage.scores["matrix"][labels.index(niche)], strict=True)
    return ", ".join(f"`{label}` {count}" for label, count in counts if count)


def results_markdown(report: Report) -> str:
    """Everything that does not depend on the machine running the command."""
    summary = [
        [
            NAMES[key],
            f"{s.macro_f1:.4f}",
            f"{s.macro_f1_ci95[0]:.4f} to {s.macro_f1_ci95[1]:.4f}",
            f"{s.macro_precision:.4f}",
            f"{s.macro_recall:.4f}",
            _failures(s),
            f"{s.mean_input_tokens:.1f}",
            f"{s.mean_output_tokens:.1f}",
            f"{s.cost_per_thousand_usd:.4f}",
        ]
        for key, s in report.stages.items()
    ]
    header = ["Stage", "Macro F1", "95% interval", "Macro precision", "Macro recall"]
    header += ["Invalid or refused", "Input tokens", "Output tokens", "USD per 1,000 Offers"]
    f1 = [
        [f"`{n}`", *(f"{s.scores['classes'][n]['f1-score']:.3f}" for s in report.stages.values())]
        for n in report.niches
    ]
    parts = [_table(header, summary)]
    if report.llm_origin:
        o = report.llm_origin
        parts.append(
            f"LLM answers: {o.model}, `{o.tag}`, digest `{o.digest}`, {o.quantization}, "
            f"{o.date}, {o.machine}, timeout {o.timeout_seconds:g} s."
        )
    parts.append("### F1 by Niche")
    parts.append(_table(["Niche", *(NAMES[key] for key in report.stages)], f1))
    for key, stage in report.stages.items():
        matrix = [[f"`{n}`", _predictions(stage, n)] for n in report.niches]
        parts += [f"### Confusion matrix: {NAMES[key]}", _table(["Actual", "Predicted"], matrix)]
    return "\n\n".join(parts)


def latency_markdown(report: Report) -> str:
    """Times change with the machine and its load, so each row has its date."""
    origin = report.llm_origin
    rows = [
        [
            NAMES[key],
            f"{s.p50_ms:.3f}",
            f"{s.p95_ms:.3f}",
            origin.date if key == "llm" and origin else report.measured_on,
        ]
        for key, s in report.stages.items()
    ]
    return _table(["Stage", "p50 (ms)", "p95 (ms)", "Measured on"], rows)


def update_document(path: Path, report: Report) -> None:
    """Replace the generated tables between their markers and keep the prose."""
    text = path.read_text(encoding="utf-8")
    for name, table in (
        ("results", results_markdown(report)),
        ("latency", latency_markdown(report)),
    ):
        start, end = (f"<!-- benchmark:{name}:{edge} -->" for edge in ("start", "end"))
        if text.count(start) != 1 or text.count(end) != 1 or text.index(end) < text.index(start):
            raise ValueError(f"{path}: expected one {start} and then one {end}")
        before, rest = text.split(start)
        text = f"{before}{start}\n\n{table}\n\n{end}{rest.split(end)[1]}"
    path.write_text(text, encoding="utf-8")


def render(
    args: argparse.Namespace, rows: Sequence[Sample], recorded: Path | None, document: Path | None
) -> str:
    """Run the benchmark for the command line, with both paths already checked."""
    report = run(args, rows, recorded)
    if document is not None:
        update_document(document, report)
    if args.json:
        return report.to_json()
    return f"{results_markdown(report)}\n\n### Latency\n\n{latency_markdown(report)}"
