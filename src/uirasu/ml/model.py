"""Train and serve offline Stage 2 models (ADRs 0019, 0021 and 0027)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import ceil
from pathlib import Path
from time import perf_counter_ns
from zipfile import BadZipFile

import sklearn
import skops.io as sio
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline, make_pipeline, make_union
from sklearn.utils.validation import check_is_fitted

from uirasu.domain.niche import UNCATEGORIZED, NicheAssignment
from uirasu.ml.data import Sample
from uirasu.ml.metrics import metrics

TRUSTED_TYPES: tuple[str, ...] = ()


class UnsafeModelError(ValueError):
    """The input is not a supported skops archive or requires unapproved types."""


def train(task: str, rows: Sequence[Sample]) -> Pipeline:
    """Fit both vocabularies and the estimator on training families only."""
    selected = [r for r in rows if r.split == "train"]
    if len({r.label for r in selected}) < 2:
        raise ValueError(f"{task} needs at least two training classes")
    features = make_union(
        TfidfVectorizer(strip_accents="unicode", ngram_range=(1, 2)),
        TfidfVectorizer(strip_accents="unicode", analyzer="char_wb", ngram_range=(3, 5)),
    )
    pipeline = make_pipeline(
        features, LogisticRegression(random_state=43, solver="saga", max_iter=500)
    )
    return pipeline.fit([r.text for r in selected], [r.label for r in selected])


def save(model: Pipeline, task: str, path: Path) -> None:
    """Persist the fitted pipeline and its training metadata together."""
    sio.dump(
        {
            "task": task,
            "labels": model.classes_.tolist(),
            "sklearn": sklearn.__version__,
            "model": model,
        },
        path,
    )


def _load(path: Path, task: str) -> Pipeline:
    data = path.read_bytes()
    try:
        return _decode(data, task)
    except (BadZipFile, KeyError, ValueError, AttributeError, TypeError, IndexError) as exc:
        raise UnsafeModelError(f"unsupported model file: {exc}") from exc


def _decode(data: bytes, task: str) -> Pipeline:
    unknown = set(sio.get_untrusted_types(data=data)).difference(TRUSTED_TYPES)
    if unknown:
        raise ValueError(f"unapproved model types: {sorted(unknown)}")
    bundle = sio.loads(data, trusted=list(TRUSTED_TYPES))
    required = {"task", "labels", "sklearn", "model"}
    if not isinstance(bundle, dict) or not required.issubset(bundle):
        raise ValueError("missing Stage 2 metadata")
    if bundle["task"] != task:
        raise ValueError(f"expected task {task}, got {bundle['task']}")
    if bundle["sklearn"] != sklearn.__version__:
        raise ValueError("scikit-learn version mismatch, retrain the model")
    model = bundle["model"]
    if not isinstance(model, Pipeline) or len(model.steps) != 2:
        raise ValueError("expected a two-step Stage 2 pipeline")
    if not isinstance(model[0], FeatureUnion) or not isinstance(model[1], LogisticRegression):
        raise ValueError("expected TF-IDF features and logistic regression")
    check_is_fitted(model)
    if bundle["labels"] != model.classes_.tolist():
        raise ValueError("invalid model or label mismatch")
    return model


@dataclass(frozen=True, slots=True)
class Prediction:
    label: str
    confidence: float


class _Classifier:
    task: str
    fallback: str

    def __init__(self, path: Path, min_confidence: float = 0.0) -> None:
        if isinstance(min_confidence, bool) or not 0 <= min_confidence <= 1:
            raise ValueError("min_confidence must be between 0 and 1")
        self.min_confidence = min_confidence
        self._model = _load(path, self.task)

    def predict(self, text: str) -> Prediction:
        """Return the raw best class and probability for routing (ADR 0021)."""
        if not isinstance(text, str):
            raise TypeError(f"expected a string, got {type(text).__name__}")
        features = self._model[0].transform([text])
        if not features.nnz:
            return Prediction(self.fallback, 0.0)
        probabilities = self._model[1].predict_proba(features)[0]
        best = int(probabilities.argmax())
        return Prediction(str(self._model.classes_[best]), float(probabilities[best]))

    def _accepted(self, result: Prediction) -> str:
        return result.label if result.confidence >= self.min_confidence else self.fallback


class TrainedNicheClassifier(_Classifier):
    """Stage 2 implementation of the title-only port (ADR 0027)."""

    task = "niche"
    fallback = UNCATEGORIZED

    def classify(self, title: str) -> NicheAssignment:
        result = self.predict(title)
        return NicheAssignment(
            self._accepted(result), f"model {result.label}, confidence {result.confidence:.6f}"
        )


class TrainedCommentSignalClassifier(_Classifier):
    """Distinguish stock reports, sarcasm and other comments."""

    task = "comments"
    fallback = "other"

    def classify(self, text: str) -> str:
        return self._accepted(self.predict(text))


def evaluate(rows: Sequence[Sample], classify: Callable[[str], str]) -> dict[str, object]:
    """Measure single-item inference after warm-up on the fixed test partition."""
    test = [r for r in rows if r.split == "test"]
    if not test:
        raise ValueError("no test samples")
    for row in test[:10]:
        classify(row.text)
    times = []
    predicted = []
    for row in test:
        start = perf_counter_ns()
        label = classify(row.text)
        times.append((perf_counter_ns() - start) / 1e6)
        predicted.append(label)
    times.sort()
    return {
        **metrics([r.label for r in test], predicted),
        "p50_ms": times[ceil(len(test) * 0.5) - 1],
        "p95_ms": times[ceil(len(test) * 0.95) - 1],
    }
