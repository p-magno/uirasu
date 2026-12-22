"""Model-independent single-label metrics for the three stages (ADR 0019)."""

from collections.abc import Sequence
from statistics import fmean
from typing import TypedDict


class Scores(TypedDict):
    labels: list[str]
    matrix: list[list[int]]
    classes: dict[str, dict[str, float]]
    macro_f1: float


def metrics(truth: Sequence[str], predicted: Sequence[str]) -> Scores:
    """Rows are true labels, columns predictions. Undefined scores count as zero."""
    if not truth:
        raise ValueError("expected at least one true label")
    labels = sorted(set(truth) | set(predicted))
    index = {label: i for i, label in enumerate(labels)}
    matrix = [[0] * len(labels) for _ in labels]
    for actual, guess in zip(truth, predicted, strict=True):
        matrix[index[actual]][index[guess]] += 1
    classes = {}
    for label, i in index.items():
        hits = matrix[i][i]
        actual_count = sum(matrix[i])
        guessed = sum(row[i] for row in matrix)
        classes[label] = {
            "precision": hits / (guessed or 1),
            "recall": hits / (actual_count or 1),
            "f1-score": 2 * hits / (actual_count + guessed),
        }
    return Scores(
        labels=labels,
        matrix=matrix,
        classes=classes,
        macro_f1=fmean(c["f1-score"] for c in classes.values()),
    )
