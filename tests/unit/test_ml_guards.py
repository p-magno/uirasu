"""Hand-made defects in the Stage 2 boundary (ADR 0019)."""

import pickle
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from uirasu.ml.data import Sample
from uirasu.ml.metrics import metrics

pytestmark = pytest.mark.unit


def test_true_rows_to_predicted_rows() -> None:
    assert metrics(["a", "a", "b"], ["b", "b", "b"])["matrix"] == [[0, 2], [0, 1]]


@pytest.fixture
def model_module() -> ModuleType:
    pytest.importorskip("sklearn")
    pytest.importorskip("skops.io")
    from uirasu.ml import model

    return model


def test_allow_list_to_trust_everything(
    tmp_path: Path, model_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    import skops.io as sio

    path = tmp_path / "fake.skops"
    sio.dump(Sample("id", "text", "x", "g", "train"), path)

    def unexpected_load(*args: object, **kwargs: object) -> None:
        pytest.fail("unapproved types must be rejected before deserialization")

    monkeypatch.setattr(sio, "loads", unexpected_load)
    with pytest.raises(model_module.UnsafeModelError, match="Sample"):
        model_module.TrainedNicheClassifier(path)


def test_skops_to_pickle(tmp_path: Path, model_module: ModuleType) -> None:
    marker = tmp_path / "executed"

    class Payload:
        def __reduce__(self) -> tuple[Callable[..., None], tuple[Path]]:
            return Path.touch, (marker,)

    path = tmp_path / "fake.skops"
    path.write_bytes(pickle.dumps(Payload()))
    with pytest.raises(model_module.UnsafeModelError):
        model_module.TrainedNicheClassifier(path)
    assert not marker.exists()


def test_threshold_to_always_accept_and_test_to_train(
    tmp_path: Path, model_module: ModuleType
) -> None:
    rows = [Sample(x, x, x, x, "train") for x in ["tablet", "mouse"]]
    rows.append(Sample("3", "banana", "secret", "3", "test"))
    pipeline = model_module.train("niche", rows)
    assert "secret" not in pipeline.classes_
    path = tmp_path / "tiny.skops"
    model_module.save(pipeline, "niche", path)
    strict = model_module.TrainedNicheClassifier(path, min_confidence=1)
    raw = strict.predict("tablet")
    assert raw.label == "tablet"
    assert 0.5 < raw.confidence < 1
    assert strict.classify("tablet").is_uncategorized
    report = model_module.evaluate(rows, lambda text: "secret")
    assert report["labels"] == ["secret"]


def test_empty_inputs_and_threshold(tmp_path: Path, model_module: ModuleType) -> None:
    with pytest.raises(ValueError, match="min_confidence"):
        model_module.TrainedNicheClassifier(tmp_path, min_confidence=1.1)
    with pytest.raises(ValueError, match="training classes"):
        model_module.train("niche", [])
    with pytest.raises(ValueError, match="test samples"):
        model_module.evaluate([], str)
    with pytest.raises(ValueError, match="true label"):
        metrics([], [])


@pytest.mark.parametrize(
    ("key", "value", "error"), [("labels", [], "label"), ("sklearn", "0", "version")]
)
def test_invalid_metadata(
    tmp_path: Path, model_module: ModuleType, key: str, value: object, error: str
) -> None:
    import skops.io as sio

    rows = [Sample(x, x, x, x, "train") for x in ("other", "sarcasm")]
    path = tmp_path / "comments.skops"
    model_module.save(model_module.train("comments", rows), "comments", path)
    assert model_module.TrainedCommentSignalClassifier(path, 1).classify("sarcasm") == "other"
    bundle = sio.load(path)
    bundle[key] = value
    sio.dump(bundle, path)
    with pytest.raises(ValueError, match=error):
        model_module.TrainedCommentSignalClassifier(path)


@pytest.mark.parametrize("archive", [{}, ["niche"]])
def test_unsupported_archive(tmp_path: Path, model_module: ModuleType, archive: object) -> None:
    import skops.io as sio

    path = tmp_path / "foreign.skops"
    sio.dump(archive, path)
    with pytest.raises(model_module.UnsafeModelError, match="unsupported"):
        model_module.TrainedNicheClassifier(path)
